"""Standard application library. Namak strings are UTF-8 bytes at the VM boundary."""
import json
import math
import re
import sys
import zipfile
from pathlib import Path

S,U,B,J,F='str','u64','bool','jsonval','f64'
# Signatures are shared by the parser, interpreter and browser compiler.
SIG = {
    'trim':((S,),S),'upper':((S,),S),'lower':((S,),S),'chars':((S,),U),
    'contains':((S,S),B),'ends_with':((S,S),B),'replace':((S,S,S),S),
    'substr':((S,U,U),S),'split':((S,S),J),'join':((J,S),S),
    'decimal':((U,),S),'parse_u64':((S,),U),'is_u64':((S,),B),
    'json_clone':((J,),J),'json_parse':((S,),J),'json_stringify':((J,),S),'json_kind':((J,),S),
    'dict_new':((),J),'list_new':((),J),'json_null':((),J),
    'json_text':((S,),J),'json_u64':((U,),J),'json_bool':((B,),J),'json_real':((F,),J),
    'as_str':((J,),S),'as_u64':((J,),U),'as_bool':((J,),B),'as_real':((J,),F),
    'get':((J,S),J),'has':((J,S),B),'keys':((J,),J),'item':((J,U),J),
    'size':((J,),U),'put':((J,S,J),None),'push':((J,J),None),
    'arg':((U,),S),'argc':((),U),'read_text':((S,),S),'exists':((S,),B),
    'write_text':((S,S),None),'append_text':((S,S),None),
}

import services
SIG.update(services.SIG)

def check_kind(value,kind):
    if type(value) is not kind:
        raise ValueError('expected '+{str:'a string',int:'an integer',bool:'a boolean',
                                     dict:'an object',list:'a list'}[kind])
    return value

def unsigned(n):
    if not 0<=n<2**64: raise ValueError('unsigned integer out of range')
    return n

def digits(s):
    return bool(re.fullmatch(r'[0-9]+',s)) and len(s.lstrip('0'))<=20 and int(s.lstrip('0') or '0')<2**64

def parsed(s):
    def finite(token):
        f=float(token)
        if not math.isfinite(f): raise ValueError('number outside JSON range')
        return f
    return json.loads(s,parse_float=finite,parse_constant=finite)

def encode(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':'))

def check_insert(dst,v):
    # Mutable containers alias. Reject back-edges before modifying the destination.
    stack=[v]
    seen=set()
    while stack:
        node=stack.pop()
        if node is dst: raise ValueError('cyclic JSON value')
        if id(node) in seen: continue
        seen.add(id(node))
        if isinstance(node,list):stack.extend(node)
        if isinstance(node,dict):stack.extend(node.values())

def call(vm,name,raw):
    types,result=SIG[name]
    args=[v.decode() if t in (S,"handler") else v for t,v in zip(types,raw)]
    answer=invoke(vm,name,*args)
    return answer.encode() if result==S else answer

def invoke(vm,name,*args):
    a,b,c=(args+(None,None,None))[:3]
    if name=='trim':return a.strip()
    if name=='upper':return a.upper()
    if name=='lower':return a.lower()
    if name=='chars':return len(a)
    if name=='contains':return b in a
    if name=='ends_with':return a.endswith(b)
    if name=='replace':return a.replace(b,c)
    if name=='substr':
        if not b<=c<=len(a):raise ValueError('substring out of range')
        return a[b:c]
    if name=='split':return a.split(b)
    if name=='join':
        check_kind(a,list)
        return b.join(check_kind(v,str) for v in a)
    if name=='decimal':return str(a)
    if name=='is_u64':return digits(a)
    if name=='parse_u64':
        if not digits(a):raise ValueError('invalid unsigned integer')
        return int(a.lstrip('0') or '0')
    if name=='json_clone':return parsed(encode(a))
    if name=='json_parse':return parsed(a)
    if name=='json_stringify':return encode(a)
    if name=='json_kind':
        return {dict:'object',list:'array',type(None):'null',int:'number',float:'number',
                str:'string',bool:'boolean'}[type(a)]
    if name=='dict_new':return {}
    if name=='list_new':return []
    if name=='json_null':return None
    if name in ('json_text','json_bool','json_u64','json_real'):return a
    if name=='as_str':return check_kind(a,str)
    if name=='as_u64':return unsigned(check_kind(a,int))
    if name=='as_bool':return check_kind(a,bool)
    if name=='as_real':
        if type(a) not in (int,float) or not math.isfinite(float(a)):raise ValueError('expected finite number')
        return float(a)
    if name=='get':
        if b not in check_kind(a,dict):raise ValueError('missing object key')
        return a[b]
    if name=='has':return b in check_kind(a,dict)
    if name=='keys':return list(check_kind(a,dict))
    if name=='item':
        if b>=len(check_kind(a,list)):raise ValueError('list index out of range')
        return a[b]
    if name=='size':
        if type(a) not in (dict,list):raise ValueError('expected object or list')
        return len(a)
    if name=='put':
        check_kind(a,dict)
        check_insert(a,c)
        a[b]=c
        return
    if name=='push':
        check_kind(a,list)
        check_insert(a,b)
        a.append(b)
        return
    if name=='argc':return len(vm.argv)
    if name=='arg':
        if a>=len(vm.argv):raise ValueError('missing argument')
        return vm.argv[a]
    if name=='exists':return Path(a).is_file()
    if name=='read_text':return Path(a).read_bytes().decode('utf8')
    if name in ('write_text','append_text'):
        with open(a,'xb' if name=='write_text' else 'ab') as f:f.write(b.encode())
        return
    if name in services.SIG:
        if not hasattr(vm,'services'):vm.services=services.Services()
        return vm.services.invoke(vm,name,*args)
    raise ValueError('unavailable application function '+name)

def bundle(source,out,checked=False):
    """Zip an expanded source and its runtime without including user files."""
    base=Path(__file__).parent
    if out.suffix!='.pyz':raise ValueError('use a new .pyz output for --app')
    with zipfile.ZipFile(out,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for p in base.glob('*.py'):
            z.write(p,p.name)
        z.write(base.parent/'LICENSE','LICENSE')
        z.writestr('app.namak',source)
        if checked:z.writestr('checked','1')
        z.writestr('__main__.py',"""import sys, zipfile, namak
sys.stdout.reconfigure(encoding='utf-8')
try:
    with zipfile.ZipFile(sys.argv[0]) as z:
        program=namak.Parser(z.read('app.namak').decode(),checked='checked' in z.namelist()).parse()
    namak.Interpreter(program,sys.argv[1:]).run()
except (namak.Error, OSError, ValueError, RecursionError) as e:
    sys.exit(str(e))
""")

# Browser callbacks use the same checked string signature as service handlers.
WEB={
    'on_click':((S,'handler'),None),'on_input':((S,'handler'),None),
    'set_text':((S,S),None),'value':((S,),S),'set_value':((S,S),None),
    'enabled':((S,B),None),'connected':((),B),
    'set_list':((S,J),None),
    'web_get':((S,'handler'),None),'web_post':((S,S,'handler'),None),
    'recall':((S,),S),'remember':((S,S),None),
}
SIG.update(WEB)

# A view is rebuilt from a persisted string after each action.
UI={
    'ui_state':((),S),'ui_title':((S,),None),'ui_text':((S,),None),
    'ui_metric':((S,S),None),'ui_progress':((U,U),None),
    'ui_action':((S,S,'handler'),None),'ui_button':((S,S,'handler'),None),
}
SIG.update(UI)
