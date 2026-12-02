const get=id=>document.getElementById(id);
const uniq=xs=>[...new Set(xs)];
const prefixOf=(a,k)=>a.slice(0,k);
const file=p=>"F"+p;
const integerGcd=(a,b)=>{while(b){[a,b]=[b,a%b]}return a;};
let selected=0, step=0, kind="read", revealed=false;

function slots(lists,reserve){
  const out=[];
  for(const list of lists){
    const p=[...list,...reserve].find(v=>!out.includes(v));
    if(p!==undefined)out.push(p);
  }
  return out;
}
function state(history,cap){
  let t=[],r=[],s=[],n=0;
  for(const e of history){
    if(e.search.length){s=prefixOf(uniq([...e.search,...s]),cap);n=Math.min(cap,e.search.length);}
    if(e.action){
      const [type,p]=e.action;t=prefixOf(uniq([p,...t]),cap);
      if(type==="read")r=prefixOf(uniq([p,...r]),cap);
    }
  }
  return {t,r,s,n};
}
function limited(m,op){
  const last=m.s.slice(0,m.n),reserve=uniq([...m.t,...last,...m.s]);
  return slots(op==="read"?[m.r,last,last]:[m.t,m.t,m.t],reserve);
}
function shared(history){
  let x=[];
  for(const e of history){
    if(e.search.length)x=prefixOf(uniq([...e.search,...x]),9);
    if(e.action)x=prefixOf(uniq([e.action[1],...x]),9);
  }
  return x;
}
function unlimited(history,op,tie){
  const m=state(history,Infinity),lists=[],keys=new Set();
  for(const e of history)if(e.search.length){
    const h=e.search.join("/");if(!keys.has(h)){keys.add(h);lists.push(e.search);}
  }
  let unit=1n;
  for(const l of lists){const len=BigInt(l.length);unit=unit/integerGcd(unit,len)*len;}
  const values=new Map();
  for(const l of lists)for(let j=0;j<l.length;j++){
    const p=l[j],v=values.get(p)||[0n,j];values.set(p,[v[0]+unit/BigInt(l.length),Math.min(j,v[1])]);
  }
  const votes=[...values.keys()].sort((a,b)=>{
    const [va,pa]=values.get(a),[vb,pb]=values.get(b);
    if(va!==vb)return va>vb?-1:1;
    return pa-pb||tie.indexOf(a)-tie.indexOf(b);
  });
  const last=lists.at(-1)||[],reserve=uniq([...m.t,...last,...votes]);
  return slots(op==="read"?[m.r,last,last]:[m.t,m.t,m.t],reserve);
}
function format(node,paths){
  node.replaceChildren();
  if(!paths.length){const v=document.createElement("span");v.className="dash";v.textContent="Empty";node.append(v);}
  for(const p of paths){const v=document.createElement("span");v.className="chip";v.textContent=file(p);node.append(v);}
}
function observation(type,values){
  const wrap=document.createElement("div");wrap.className="item";
  const name=document.createElement("span");name.className="type";name.textContent=type;
  const chips=document.createElement("span");chips.className="chips";format(chips,values);
  wrap.append(name,chips);return wrap;
}
function render(){
  const scene=SCENES[selected], history=scene.events.slice(0,step), next=scene.events[step];
  const m=state(history,3),two=state(history,2),maximum=scene.events.length-1;
  for(const [id,values] of [["T",m.t],["R",m.r],["S",m.s],["k3",limited(m,kind)],["k2",limited(two,kind)],["lru9",shared(history).slice(0,3)],["full",unlimited(history,kind,scene.tie_order)]])format(get(id),values);
  get("count").textContent=String(m.n);
  get("counter").textContent=step+" / "+maximum+" completed";
  get("restart").disabled=get("prev").disabled=step===0;
  get("end").disabled=get("next").disabled=step===maximum;
  for(const t of ["read","edit"])get(t).setAttribute("aria-pressed",String(t===kind));
  get("rule").textContent=kind==="read"?"Read uses R, then the latest search twice. Empty slots draw from T, the latest search and S.":"Edit draws three different files from T. Empty slots draw from T, the latest search and S.";
  get("reveal").textContent=revealed?"Hide recorded event":"Reveal recorded event";
  get("reveal").setAttribute("aria-expanded",String(revealed));get("actual").hidden=!revealed;
  let outcome="";
  if(revealed){
    if(next.search.length)outcome+="Recorded search: "+next.search.map(file).join(", ")+". ";
    if(next.action){
      const [actual,p]=next.action;
      const rs=limited(m,actual),i=rs.indexOf(p);
      outcome+="Recorded "+actual+": "+file(p)+". Queues of three for "+actual+": "+(i<0?"outside the top three.":"position "+(i+1)+".");
      if(kind!==actual)outcome+=" The recommendations above are set to "+kind+".";
    }
  }
  get("actual").textContent=outcome;
  const events=get("events");events.replaceChildren();get("empty").hidden=!!history.length;
  for(const e of history){
    const li=document.createElement("li");li.className="event";
    const n=document.createElement("span");n.className="node";n.textContent="Node "+e.node;
    const div=document.createElement("div");
    if(e.search.length)div.append(observation("Search",e.search));
    if(e.action)div.append(observation(e.action[0]==="read"?"Read":"Edit",[e.action[1]]));
    li.append(n,div);events.append(li);
  }
  get("source").textContent="Moatless · SWE-bench · anonymized trace "+scene.trace+" · forecasting node "+next.node;
}
function move(value){step=value;revealed=false;render();}
function openCase(index){selected=index;const s=SCENES[index];kind=s.type;get("case").value=index;move(s.events.length-1);}
get("case").replaceChildren(...SCENES.map((s,i)=>new Option(s.title,String(i))));
get("case").onchange=e=>openCase(Number(e.target.value));
get("restart").onclick=()=>move(0);get("prev").onclick=()=>move(step-1);
get("next").onclick=()=>move(step+1);get("end").onclick=()=>move(SCENES[selected].events.length-1);
get("reveal").onclick=()=>{revealed=!revealed;render();};
for(const t of ["read","edit"])get(t).onclick=()=>{kind=t;revealed=false;render();};
openCase(0);
