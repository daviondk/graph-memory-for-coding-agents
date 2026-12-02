"use strict";
const $=id=>document.getElementById(id);
const labels={Rows:"Canonical full rows",Control:"Without receiver context",Shared:"Shared word dictionary",Standard:"DEFLATE & relative rows",Combined:"All reply formats",
 Global:"Unfiltered",Pushdown:"Choose source filter"};
const fields=["session","step","budget","method","predicate","codec"];
let catalog,serial=0;
function el(tag,txt){const n=document.createElement(tag);if(txt!==undefined)n.textContent=txt;return n}
function options(id,rows){const sel=$(id);sel.replaceChildren(...rows.map(([value,txt])=>{const o=el("option",txt);o.value=value;return o}))}
function dl(id,rows){$(id).replaceChildren(...rows.flatMap(([k,v])=>[el("dt",k),el("dd",String(v))]))}
function src(keys){return keys.length?keys.map(k=>"S"+k).join(", "):"None"}
function headline(q){return q.method+" · "+labels[q.predicate]+" · "+labels[q.codec]}
async function fetchJSON(url){
 const r=await fetch(url);const obj=await r.json();if(!r.ok)throw Error(obj.error||("HTTP "+r.status));return obj;
}
function query(v){return "/open?"+new URLSearchParams(Object.entries(v).filter(([k,val])=>fields.includes(k)&&val!=null))}
function settings(){return Object.fromEntries(fields.map(k=>[k,$(k).value]))}
function alternate(a,comparison){
 const b={...a};
 if(comparison==="predicate")b.predicate=a.predicate==="Pushdown"?"Global":"Pushdown";
 if(comparison==="method")b.method=a.method==="HybridLRU"?"InternPool":"HybridLRU";
 if(comparison==="rows")b.codec=a.codec==="Rows"?"Combined":"Rows";
 if(comparison==="control")b.codec=a.codec==="Control"?"Combined":"Control";
 if(comparison==="standard")b.codec=a.codec==="Standard"?"Combined":"Standard";return b;
}
function render(a,b){
 $("comparison").replaceChildren(...[a,b].map(item=>{
   const tr=el("tr");[headline(item),item.before+" / "+item.cap+" B",item.sql.length,item.blob+" B",
   item.request.length/2+" B",item.response.length/2+" B",item.used+" B"].forEach(x=>tr.append(el("td",x)));return tr;
 }));
 const label=f=>a.labels[String(f)];
 $("target").textContent=label(a.file)+" · native Read "+a.step+" · after search S"+a.latest+" · "+a.answer.length+" matching searches";
 $("answer").replaceChildren(...a.answer.map(([k,files])=>{
   const row=el("div");row.className="source";row.append(el("strong","S"+k));const tags=el("div");tags.className="tokens";
   files.forEach(f=>{const t=el("span",label(f));t.className="token"+(f===a.file?" hit":"");t.title="0x"+f.toString(16).padStart(13,"0");tags.append(t)});row.append(tags);return row;
 }));
 if(!a.answer.length)$("answer").append(el("p","No earlier search contains this file."));
 dl("identifiers",Object.entries(a.labels).sort((a,b)=>+a[1].slice(1)-(+b[1].slice(1))).map(([k,v])=>[v,"0x"+Number(k).toString(16).padStart(13,"0")]));
 $("receipt").textContent=a.sql.length?"The archive executed one lookup for this open.":"The client proved the complete answer locally.";
 dl("facts",[["Local matching sources",src(a.local)],["Unresolved sources",src(a.uncertain)],["Source filter",a.source_filter||"No request"],
 ["Filter operands",src(a.filter_keys)],["Sources sent",src(a.decoded)],["Encoder-only sources",src(a.anchors)],["Selected encoding",a.codec==="Rows"?"Canonical rows":a.codec_mode==null?"Empty":({0:"Packed 52-bit IDs",1:"Omit the query ID",2:"Reply word dictionary",3:"Raw DEFLATE",4:"Receiver word dictionary",17:"Relative-row coding"}[a.codec_mode]||"DEFLATE variant "+a.codec_mode)]]);
 $("sqlbox").classList.toggle("hidden",!a.sql.length);$("statement").textContent=a.sql.join("\n");
 $("blobs").replaceChildren(...a.sql_rows.map(r=>el("pre","S"+r.source+" · "+r.blob.length/2+" B · "+r.blob)));
 $("request").textContent=a.request||"No packet";$("response").textContent=a.response||"No packet";
 $("sizesbox").classList.toggle("hidden",!Object.keys(a.candidate_sizes).length);
 dl("sizes",Object.entries(a.candidate_sizes).map(([k,v])=>[labels[k],v+" B"]));
 $("status").textContent="Open "+a.step+" verified by a full scan of the preceding searches. Both plans recovered the same ordered evidence.";
}
async function run(input,comparison,scene,update=true){
 const token=++serial;$("status").textContent="Replaying the session…";document.body.dataset.ready="false";
 try{
  const c={...input};if(c.step==="")delete c.step;
  const [a,b]=await Promise.all([fetchJSON(query(c)),fetchJSON(query(alternate(c,comparison)))]);
  if(token!==serial)return;
  if(JSON.stringify(a.answer)!==JSON.stringify(b.answer))throw Error("The two answers differ.");
  options("step",a.steps.map((v,i)=>[v,"Read "+v+" · "+(i+1)+" of "+a.steps.length]));
  fields.forEach(k=>$(k).value=a[k]);$("contrast").value=comparison;
  document.querySelectorAll("[data-scene]").forEach(n=>n.classList.toggle("active",n.dataset.scene===scene));
  render(a,b);document.body.dataset.ready="true";
  if(update){const params=new URLSearchParams(fields.map(k=>[k,a[k]]));params.set("contrast",comparison);if(scene)params.set("scene",scene);history.pushState(null,"","?"+params)}
 }catch(e){if(token===serial){$("status").textContent="Replay failed. "+e.message;document.body.dataset.ready="error"}}
}
async function initial(){
 catalog=await fetchJSON("/catalog");options("session",catalog.sessions.map(s=>[s.id,"Session "+String(s.index).padStart(2,"0")+" · "+s.opens+" opens"]));
 for(const [id,n] of [["method","methods"],["codec","codecs"],["predicate","predicates"]])options(id,catalog[n].map(v=>[v,labels[v]||v]));
 const loadURL=()=>{
  const params=new URLSearchParams(location.search);
  if(!params.has("session"))return run(catalog.scenes.filter,"predicate","filter",false);
  const c={...catalog.scenes.filter};fields.forEach(k=>{if(params.has(k))c[k]=params.get(k)});
  return run(c,params.get("contrast")||"predicate",params.get("scene")||null,false);
 };
 for(const id of [...fields,"contrast"])$(id).addEventListener("change",()=>{const c=settings();if(id==="session")delete c.step;run(c,$("contrast").value,null)});
 document.querySelectorAll("[data-scene]").forEach(n=>n.addEventListener("click",()=>{const key=n.dataset.scene;
  run(catalog.scenes[key],{filter:"predicate",eviction:"method",context:"control"}[key],key)}));
 window.addEventListener("popstate",loadURL);await loadURL();
}
initial().catch(e=>{document.body.dataset.ready="error";$("status").textContent=e.message});
