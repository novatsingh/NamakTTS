  const root=document.getElementById('view');
  const key="namak:ui:"+location.pathname+":"+document.title;
  let state="",card=null;
  try{state=localStorage.getItem(key)??"";}catch{}
  function display() {
    root.replaceChildren();
    card=null;
    run('main');
  }
  function add(tag,s="",parent=root){
    assert(root.getElementsByTagName("*").length<1024,"Too many controls");
    const node=document.createElement(tag);
    node.textContent=s;
    parent.appendChild(node);
    return node;
  }
  function button(title,payload,handler,primary){
    const btn=add("button",get(title)), data=get(payload), fn=get(handler);
    card=null;
    if(primary)btn.className="primary";
    btn.onclick=()=>{
      try{
        state=get(api[fn](put(data)));
        try{localStorage.setItem(key,state);}catch{}
        display();
      }catch(error){fail(error);}
      finally{pool.length=count;}
    };
  }
  Object.assign(host,{
    ui_state:()=>put(state),
    ui_title:i=>{card=null;add("h1",get(i));},
    ui_metric:(i,j)=>{card=add("section");add("strong",get(i),card);add("span",get(j),card);},
    ui_text:i=>{add("p",get(i),card??root);},
    ui_progress:(v,max)=>{
      assert(max!==0n,"Expected a positive goal");
      const bar=add("progress","",card??root);
      bar.max=Number(unsigned(max));
      bar.value=Number(unsigned(v));
      bar.setAttribute("aria-label","Progress");
    },
    ui_action:(i,j,k)=>button(i,j,k,true),
    ui_button:(i,j,k)=>button(i,j,k,false)
  });
