"""Hosted networking, SQLite and independent string tasks."""
import asyncio
import concurrent.futures
import contextlib
import json
import sqlite3
import urllib.parse
import urllib.request
import http.client
from pathlib import Path

S,U,J,H='str','u64','jsonval','handler'
SIG={
    'sql_exec':((S,S,J),U),'sql_query':((S,S,J),J),
    'spawn':((H,S),U),'await_task':((U,),S),
    'route':((S,S,H),None),'page':((S,S),None),'listen':((U,),None),
    'http_get':((S,),S),'http_post':((S,S),S),
}
LIMIT=1024*1024

def reject_constant(token):
    raise ValueError("invalid JSON number")

def query(path,statement,params,read):
    if not isinstance(params,list) or any(isinstance(x,(list,dict)) for x in params):
        raise ValueError('bind a list of JSON scalars')
    if not path or path==':memory:':raise ValueError('use a database file')
    try:
        with contextlib.closing(sqlite3.connect(path)) as db,db:
            cur=db.execute(statement,params)
            if not read:return max(0,cur.rowcount)
            if not cur.description:raise ValueError('query must return rows')
            columns=[x[0] for x in cur.description]
            if len(set(columns))!=len(columns):raise ValueError('use distinct column names')
            rows=[dict(zip(columns,row)) for row in cur]
            json.dumps(rows,allow_nan=False)
            return rows
    except (sqlite3.Error,TypeError) as exc:raise ValueError(str(exc)) from exc

def request(url,body=None):
    if urllib.parse.urlsplit(url).scheme not in ('http','https'):raise ValueError('expected HTTP or HTTPS')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    req=urllib.request.Request(url,None if body is None else body.encode(),
                               {'Content-Type':'text/plain; charset=utf-8'})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=10) as response:
            data=response.read(LIMIT+1)
            if len(data)>LIMIT:raise ValueError('response too large')
            return data.decode()
    except http.client.HTTPException as exc:raise ValueError(str(exc)) from exc

def callback(vm_type,program,argv,name,text):
    # No reference to the parent interpreter, mutable arguments or task map
    # crosses a worker boundary. Program metadata is read-only after parsing.
    child=vm_type(program,argv)
    child.in_callback=True
    params,_,body=child.funcs[name]
    try:return child.execute(body,{params[0]:text.encode()}).decode()
    finally:
        if hasattr(child,'services'):child.services.close()

class Services:
    def __init__(self):
        self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=4)
        self.tasks={}
        self.next=0
        self.routes={}

    def close(self):
        self.pool.shutdown(wait=True,cancel_futures=True)

    def invoke(self,vm,name,*args):
        if name in ('sql_exec','sql_query'):return query(*args,name=='sql_query')
        if name in ('http_get','http_post'):return request(*args)
        if getattr(vm,'in_callback',False):raise ValueError('server and task operations require main context')
        if name=='spawn':
            if len(self.tasks)>=64:raise ValueError('await a pending task first')
            self.next+=1
            self.tasks[self.next]=self.pool.submit(callback,type(vm),vm.funcs,tuple(vm.argv),*args)
            return self.next
        if name=='await_task':
            job=self.tasks.pop(args[0],None)
            if job is None:raise ValueError('unknown or consumed task')
            return job.result()
        if name in ('route','page'):
            method,path,target=args if name=='route' else ('GET',*args)
            if method not in ('GET','POST') or not path.startswith('/') or '?' in path:
                raise ValueError('expected GET or POST and a literal path')
            key=(method,path)
            if key in self.routes:raise ValueError('duplicate route')
            self.routes[key]=(name,Path(target).read_bytes() if name=='page' else target)
            return
        port=args[0]
        if port>65535:raise ValueError('invalid port')
        try:asyncio.run(self.serve(vm,port))
        except KeyboardInterrupt:pass

    async def serve(self,vm,port):
        active=0
        async def handle(reader,writer):
            nonlocal active
            if active>=16:
                writer.close()
                return
            active+=1
            try:
                try:
                    async with asyncio.timeout(10):
                        status,mime,data=await self.dispatch(vm,reader,writer.get_extra_info('sockname')[1])
                except (ValueError,UnicodeError,asyncio.IncompleteReadError,asyncio.LimitOverrunError,TimeoutError):
                    status,mime,data='400 Bad Request','text/plain',b'Bad request'
                except Exception:
                    status,mime,data='500 Internal Server Error','text/plain',b'Handler failed'
                writer.write((f'HTTP/1.1 {status}\r\nContent-Type: {mime}; charset=utf-8\r\n'
                              f'Content-Length: {len(data)}\r\nConnection: close\r\n'
                              'X-Content-Type-Options: nosniff\r\nCache-Control: no-store\r\n\r\n').encode()+data)
                await asyncio.wait_for(writer.drain(),5)
            except (ConnectionError,TimeoutError):pass
            finally:
                active-=1
                writer.close()
        server=await asyncio.start_server(handle,'127.0.0.1',port,limit=16384)
        print('http://127.0.0.1:'+str(server.sockets[0].getsockname()[1]),flush=True)
        async with server:await server.serve_forever()

    async def dispatch(self,vm,reader,port):
        head=await reader.readuntil(b'\r\n\r\n')
        line,*headers=head[:-4].decode('ascii').split('\r\n')
        method,url,version=line.split(' ')
        if version!='HTTP/1.1' or not url.startswith('/'):raise ValueError()
        fields={}
        for entry in headers:
            key,val=entry.split(':',1)
            key=key.lower()
            if key.strip()!=key or key in fields:raise ValueError()
            fields[key]=val.strip()
        host=fields.get('host','')
        if (host not in (f'127.0.0.1:{port}',f'localhost:{port}') or
            fields.get('origin','http://'+host)!='http://'+host or
            fields.get('sec-fetch-site','none') not in ('same-origin','none')):
            return '403 Forbidden','text/plain',b'Forbidden'
        size=fields.get('content-length','0')
        if 'transfer-encoding' in fields or not size.isdecimal() or int(size)>LIMIT:raise ValueError()
        body=(await reader.readexactly(int(size))).decode()
        path,_,query_string=url.partition('?')
        entry=self.routes.get((method,path))
        if entry is None:return '404 Not Found','text/plain',b'No route'
        kind,target=entry
        if kind=='page':return '200 OK','text/html',target
        try:
            text=await asyncio.get_running_loop().run_in_executor(
                self.pool,callback,type(vm),vm.funcs,tuple(vm.argv),target,query_string if method=='GET' else body)
            json.loads(text,parse_constant=reject_constant)
            return '200 OK','application/json',text.encode()
        except Exception as exc:raise RuntimeError('handler failed') from exc
