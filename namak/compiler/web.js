// Namak browser host. Handles are scoped to a single synchronous Wasm call.
(() => {
  "use strict";
  const pool = __LITERALS__;
  const count = pool.length, get = i => pool[i], put = v => pool.push(v)-1;
  const unsigned = n => BigInt.asUintN(64,n);
  const assert = (test,msg="Invalid Namak value") => { if (!test) throw Error(msg); };
  const kind = x => x===null ? 'null' : Array.isArray(x) ? 'array' : typeof x;
  function checked(i,type) {
    const x=get(i);
    assert(kind(x)===type,"Expected "+type);
    return x;
  }
  const obj = i => checked(i,"object"), arr = i => checked(i,"array");
  const safe = n => {
    assert(Number.isSafeInteger(n) && n>=0,"Expected a safe unsigned JSON integer");
    return n;
  };
  function acyclic(dst,x,seen=new Set()) {
    assert(dst!==x,"Cyclic JSON value");
    if (x && typeof x==='object' && !seen.has(x)) {
      seen.add(x);
      for (const child of Object.values(x)) acyclic(dst,child,seen);
    }
  }
  function elem(i) {
    const el=document.getElementById(get(i));
    assert(el,"Unknown element "+get(i));
    return el;
  }
  function output(text) {
    const el=document.getElementById("output");
    if (el) el.textContent+=text+"\n";
    else console.log(text);
  }
  function fail(err) {
    const el=document.getElementById("error") || document.body.appendChild(document.createElement('pre'));
    el.setAttribute("role","alert");
    el.textContent=String(err);
    console.error(err);
  }
  let api;
  function run(fn,v) {
    try { if (v===undefined) api[fn](); else api[fn](put(v)); }
    catch(err) { fail(err); }
    finally { pool.length=count; }
  }
  function bind(event,id,cb) {
    const el=elem(id), fn=get(cb);
    el.addEventListener(event,()=>run(fn,el.value??""));
  }
  async function send(path,fn,body) {
    try {
      const url=new URL(path,location.href);
      assert(url.origin===location.origin && /^https?:$/.test(url.protocol),"Expected a same-origin URL");
      const res=await fetch(url,{method:body===undefined?'GET':'POST',body,redirect:'error',signal:AbortSignal.timeout(10000)});
      assert(res.ok,"HTTP "+res.status);
      run(fn,await res.text());
    } catch(err) { fail(err); run(fn,""); }
  }
  const memory=new Map();
  const valid=s=>/^[0-9]+$/.test(s) && s.replace(/^0+/,'').length<=20 && BigInt(s)<(1n<<64n);
  function checkedU64(v,op){
    if(v<0n||v>0xffffffffffffffffn)throw Error(op+": u64 overflow");
    return v;
  }
  const host={
    checked_add:(a,b)=>checkedU64(unsigned(a)+unsigned(b),"checked_add"),
    checked_sub:(a,b)=>checkedU64(unsigned(a)-unsigned(b),"checked_sub"),
    checked_mul:(a,b)=>checkedU64(unsigned(a)*unsigned(b),"checked_mul"),
    print_str:i=>output(get(i)), print_bool:b=>output(String(!!b)), print_u64:n=>output(String(unsigned(n))),
    decimal:n=>put(String(unsigned(n))),is_u64:a=>valid(get(a)),
    parse_u64:a=>{assert(valid(get(a)));return BigInt(get(a));},
    min:(a,b)=>unsigned(a)<unsigned(b)?a:b, max:(a,b)=>unsigned(a)>unsigned(b)?a:b,
    len:a=>BigInt(new TextEncoder().encode(get(a)).length), chars:a=>BigInt([...get(a)].length),
    concat:(a,b)=>put(get(a)+get(b)),same:(a,b)=>get(a)===get(b),
    trim:a=>put(get(a).trim()),upper:a=>put(get(a).toUpperCase()),lower:a=>put(get(a).toLowerCase()),
    starts_with:(a,b)=>get(a).startsWith(get(b)),ends_with:(a,b)=>get(a).endsWith(get(b)),
    contains:(a,b)=>get(a).includes(get(b)),replace:(a,b,c)=>put(get(a).replaceAll(get(b),()=>get(c))),
    substr:(a,b,c)=>{const s=[...get(a)];assert(b>=0n && b<=c && c<=s.length);return put(s.slice(Number(b),Number(c)).join(""));},
    split:(a,b)=>{assert(get(b)!=="");return put(get(a).split(get(b)));},
    join:(a,b)=>{assert(arr(a).every(x=>typeof x==="string"));return put(arr(a).join(get(b)));},
    dict_new:()=>put(Object.create(null)),list_new:()=>put([]),json_null:()=>put(null),
    json_text:a=>a,json_bool:b=>put(!!b),json_u64:n=>put(safe(Number(unsigned(n)))),
    json_stringify:i=>put(JSON.stringify(get(i))),json_kind:i=>put(kind(get(i))),
    json_clone:i=>put(JSON.parse(JSON.stringify(get(i)))),
    json_parse:i=>put(JSON.parse(get(i),(_,v)=>{
      if (typeof v==="number") assert(Number.isFinite(v)&&(!Number.isInteger(v)||Number.isSafeInteger(v)));
      return v;
    })),
    as_str:i=>put(checked(i,"string")),as_bool:i=>checked(i,"boolean"),as_u64:i=>BigInt(safe(get(i))),
    has:(a,b)=>Object.hasOwn(obj(a),get(b)),keys:a=>put(Object.keys(obj(a))),
    get:(a,b)=>{assert(Object.hasOwn(obj(a),get(b)));return put(obj(a)[get(b)]);},
    size:i=>{assert(["array","object"].includes(kind(get(i))));return BigInt(Object.keys(get(i)).length);},
    item:(a,b)=>{assert(b>=0n && b<arr(a).length);return put(arr(a)[b]);},
    put:(a,b,c)=>{acyclic(obj(a),get(c));Object.defineProperty(obj(a),get(b),{value:get(c),enumerable:true,configurable:true,writable:true});},
    push:(a,b)=>{acyclic(arr(a),get(b));arr(a).push(get(b));},
    on_input:(a,b)=>bind("input",a,b),on_click:(a,b)=>bind("click",a,b),
    value:a=>put(elem(a).value),set_value:(a,b)=>{elem(a).value=get(b);},
    set_text:(a,b)=>{elem(a).textContent=get(b);},enabled:(a,b)=>{elem(a).disabled=!b;},
    set_list:(a,b)=>elem(a).replaceChildren(...arr(b).map(text=>{
      assert(typeof text==="string");
      const li=document.createElement("li");
      li.textContent=text;
      return li;
    })),
    connected:()=>/^https?:$/.test(location.protocol),
    web_get:(a,b)=>{send(get(a),get(b));},web_post:(a,b,c)=>{send(get(a),get(c),get(b));},
    recall:a=>{
      const key='namak:'+get(a);
      try{return put(memory.get(key)??localStorage.getItem(key)??"");}
      catch{return put(memory.get(key)??"");}
    },
    remember:(a,b)=>{
      const key='namak:'+get(a);
      memory.set(key,get(b));
      try{localStorage.setItem(key,get(b));}catch{/* Session fallback for restricted file origins. */}
    }
  };
  const bytes=Uint8Array.from(atob("__BINARY__"),c=>c.charCodeAt(0));
  WebAssembly.instantiate(bytes,{namak:host}).then(({instance})=>{
    api=instance.exports;
    run('main');
  }).catch(fail);
})();
