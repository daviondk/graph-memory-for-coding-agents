const el = (id) => document.getElementById(id);
const label = (p) => "F"+p;
const option = (value,text) => new Option(text,String(value));
let scene, file, start, pins, active, selectedSlot, message;

function fullOrder(s,mask,truncate=false) {
  const vote=new Map();
  for(let j=s.events.length-1;j>=0;j--) if(mask&(1<<j)) {
    const row=truncate?s.events[j].slice(0,3):s.events[j];
    for(const p of row) vote.set(p,(vote.get(p)||0)+s.weights[j]);
  }
  return [...vote].sort((a,b)=>b[1]-a[1]).map(item=>item[0]);
}
function compact(s,mask,from) {
  const result=[];
  for(let j=s.events.length-1;j>=from;j--) if(mask&(1<<j)) {
    for(const [p,deadline] of s.deadlines[j]) {
      if(deadline<from) continue;
      const bits=s.membership[p]&mask;
      if(31-Math.clz32(bits)!==j) continue;
      let vote=0;
      for(let t=from;t<=j;t++) if(bits&(1<<t)) vote+=s.weights[t];
      result.push([p,vote]);
    }
  }
  return result.sort((a,b)=>b[1]-a[1]).slice(0,3).map(item=>item[0]);
}
function limits(s,from,required,p) {
  const entries=new Map(); let worlds=0,absent=0;
  for(let mask=0;mask<(1<<s.events.length);mask++) {
    if((mask&((1<<from)-1)) || (mask&required)!==required) continue;
    const pos=fullOrder(s,mask).indexOf(p)+1; worlds++;
    if(pos===0) absent++;
    else if(!entries.has(pos)) entries.set(pos,mask);
  }
  return {entries,worlds,absent};
}
function tagFile(p) {
  const span=document.createElement("span"); span.textContent=label(p);
  if(p===file) span.className="target";
  return span;
}
function listLine(title,files) {
  const line=document.createElement("div");line.className="fileline";
  const name=document.createElement("span");name.className="name";name.textContent=title;line.append(name);
  for(const p of files) line.append(tagFile(p));return line;
}
function checkbox(j,kind,on,disabled,fn) {
  const lab=document.createElement("label"),ch=document.createElement("input");ch.type="checkbox";
  ch.setAttribute("aria-label",kind+" search "+(j+1));ch.checked=on;ch.disabled=disabled;
  ch.onchange=()=>{fn(ch.checked);selectedSlot=null;message="";render();};
  lab.append(ch," "+kind);return lab;
}
function render() {
  const s=scenes[scene], stats=limits(s,start,pins,file);
  el("scope").textContent=label(file)+" across "+stats.worlds+" legal "+(stats.worlds===1?"state":"states")+
    ". Absent in "+stats.absent+". Select a position to inspect its evidence.";
  const box=el("slots");box.replaceChildren();
  const max=Math.max(3,...stats.entries.keys());
  for(let r=1;r<=max;r++) {
    const b=document.createElement("button"),possible=stats.entries.has(r);b.textContent=r;
    b.dataset.possible=String(possible);b.setAttribute("aria-label","Position "+r+(possible?", attainable":", unavailable"));
    b.setAttribute("aria-pressed",String(selectedSlot===r));
    b.onclick=()=>{selectedSlot=r;
      if(possible){active=stats.entries.get(r);message="Replayed a state in which "+label(file)+" ranks "+r+".";}
      else {message="Position "+r+" is unavailable. Examined all "+stats.worlds+" legal states.";}
      render();};
    box.append(b);
  }
  el("note").textContent=message||"Solid positions have a replay witness. Dashed positions have none.";
  const raw=fullOrder(s,active), hot=compact(s,active,start), simple=fullOrder(s,active,true).slice(0,3);
  const fmt=a=>a.length?a.map(label).join(" → "):"Empty";
  el("raw").textContent=fmt(raw.slice(0,3));el("hot").textContent=fmt(hot);el("naive").textContent=fmt(simple);
  el("naive").className=fmt(simple)===fmt(hot)?"":"mismatch";
  const pos=raw.indexOf(file)+1;
  el("position").textContent=pos?label(file)+" currently ranks "+pos+".":label(file)+" is absent from the active history.";
  const list=el("events");list.replaceChildren();
  for(let j=0;j<s.events.length;j++) {
    const bit=1<<j,expired=j<start,locked=Boolean(pins&bit);
    const row=document.createElement("div");row.className="source"+(expired||!(active&bit)?" off":"");
    const hdr=document.createElement("header");hdr.append("Search "+(j+1));
    if(expired||!(active&bit)){const status=document.createElement("span");status.className="eventStatus";
      status.textContent=expired?"Outside history":"Not kept";hdr.append(status);}
    hdr.append(checkbox(j,"Keep",Boolean(active&bit),expired||locked,on=>{active=on?active|bit:active&~bit;}));
    hdr.append(checkbox(j,"Pin",locked,expired,on=>{pins=on?pins|bit:pins&~bit;if(on)active|=bit;}));
    const lists=document.createElement("div");
    lists.append(listLine("Observed",s.events[j]),listLine("Candidates",expired?[]:s.deadlines[j].filter(item=>item[1]>=start).map(item=>item[0])));
    row.append(hdr,lists);list.append(row);
  }
  el("identity").textContent="SWE-rebench · Claude Code run "+s.run+" · anonymized session "+s.session+" · search prefix "+s.stop;
}
function init(i) {
  scene=i;const s=scenes[i];file=s.file;start=0;pins=s.fixed;active=s.mask;selectedSlot=null;message="";
  el("scene").value=i;el("file").replaceChildren(...s.ids.map((_,j)=>option(j+1,label(j+1))));el("file").value=file;
  el("start").replaceChildren(...s.events.map((_,j)=>option(j,"Search "+(j+1))));el("start").value=0;
  render();
}
el("scene").replaceChildren(...scenes.map((s,i)=>option(i,s.title)));
el("scene").onchange=e=>init(Number(e.target.value));
el("file").onchange=e=>{file=Number(e.target.value);selectedSlot=null;message="";render();};
el("start").onchange=e=>{start=Number(e.target.value);const keep=~((1<<start)-1);active&=keep;pins&=keep;selectedSlot=null;message="";render();};
el("reset").onclick=()=>init(scene);init(0);
