"use strict";
const $ = id => document.getElementById(id);
const policyText = {
  HybridLRU:"HybridLRU keeps full lists in a paid working set and retains a sketch for each evicted wide list.",
  PlusBoth:"PlusBoth can keep a complete wide search when it is written or read.",
  UniformBoth:"UniformBoth uses the same full-search admission rule with a uniform partial-word sketch.",
  QueryMemo:"QueryMemo saves replies under the previously opened file identifier.",
  RawPool:"RawPool stores whole lists in one shared local budget.",
  InternPool:"InternPool keeps the smaller packed image of raw lists or lists referencing a paid file dictionary."
};
let current;
let requestId = 0;
function el(tag, value) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  return node;
}
function setUrl(step,plan,caseId=current.case) {
  const u = new URL(location.href);
  const params=new URLSearchParams({case:caseId,plan});
  if(step!==null)params.set("step",step);
  u.search=params;
  history.pushState(null,"",u);
  load();
}
function render(w) {
  current=w;
  $("cases").replaceChildren(...w.cases.map(v=>{
    const b=el("button",v.label);b.dataset.case=v.key;b.setAttribute("aria-current",String(v.key===w.case));
    b.onclick=()=>setUrl(null,v.plan,v.key);return b;
  }));
  $("open").replaceChildren(...w.steps.map(v=>{const o=el("option","Step "+v.step+" · "+v.file);o.value=v.step;
    o.selected=v.step===w.step;return o;}));
  $("open").onchange=()=>setUrl($("open").value,w.plan);
  $("steps").replaceChildren(...w.steps.filter(v=>w.steps.length<=8).map(v=>{
    const b=el("button",v.step+" · "+v.file);
    b.setAttribute("aria-current",String(v.step===w.step)); b.dataset.step=v.step;
    b.onclick=()=>setUrl(v.step,w.plan); return b;
  }));
  $("read").textContent="Read "+w.file+" at step "+w.step;
  $("scope").textContent=(w.source+1)+(w.source===0?" search":" searches")+" recorded";
  if (w.case==="memo" && w.step===w.focus) {
    const old=w.steps.find(s=>s.step===w.earlier);
    $("history").textContent="At step "+old.step+", the open of "+old.file+" matched S0. This is the first recorded open of "+w.file+" after an accepted search.";
  } else if (w.sid==="5b417e6327d534be7530" && w.step===47) {
    $("history").textContent="InternPool is missing S2 and fetches four matches. HybridLRU uses the retained sketch to rule out S2 locally.";
  } else if (w.sid==="5b417e6327d534be7530" && w.step===70) {
    $("history").textContent="HybridLRU and InternPool now fit all 11 searches in a 285 B dictionary image. PlusBoth still needs data from SQLite.";
  } else {
    $("history").textContent="Return every earlier recorded search containing "+w.file+", including its complete file order.";
  }
  $("answers").replaceChildren(...w.answer.map(r=>{
    const row=el("div");row.className="source";row.append(el("b","S"+r.source));
    const list=el("ol");r.files.forEach(f=>{const li=el("li");li.append(el("span",f));if(f===w.file)li.className="hit";list.append(li);});
    row.append(list);return row;
  }));
  if (!w.answer.length) $("answers").append(el("p","No earlier search contains this file."));
  $("identifiers").replaceChildren(el("p","Query "+w.file+" = "+w.query),
    ...w.answer.map(r=>el("p","S"+r.source+" · "+r.ids.join(" · "))));
  const c=w.selected;
  $("use").textContent=c.before.bytes+" B";
  $("cap").textContent="used of "+w.cap+" B";
  $("bar").style.width=(100*c.before.bytes/w.cap)+"%";
  $("budget").textContent=w.base+" B base allowance + 128 B extra for every policy.";
  $("local").textContent=c.before.sources.slice().sort((a,b)=>a-b).map(k=>"S"+k).join(", ")||"None";
  $("memo").textContent=w.cached_files.join(", ")||"None";
  $("memo-line").hidden=w.plan!=="QueryMemo";
  $("dictionary-line").hidden=c.before.encoding!=="dictionary";
  $("dictionary").textContent=(c.before.dictionary_entries||0)+" file IDs";
  $("sketch-line").hidden=w.plan!=="HybridLRU";
  $("sketches").textContent=(c.before.partial||[]).map(k=>"S"+k).join(", ")||"None";
  $("comparison").replaceChildren(...w.comparison.map(v=>{
    const tr=el("tr");tr.classList.toggle("active",v.name===w.plan);
    const label=el("label"),radio=el("input");
    radio.type="radio";radio.name="policy";radio.value=v.name;radio.checked=v.name===w.plan;
    radio.onchange=()=>setUrl(w.step,v.name);
    label.append(radio,document.createTextNode(v.name));
    const th=el("th");th.scope="row";th.append(label);tr.append(th);
    for (const cell of [v.used+" B",v.selects,v.rows,v.blob+" B",v.exchange+" B"]) tr.append(el("td",cell));
    return tr;
  }));
  $("receipt-title").textContent=w.plan+" · "+(c.selects?"SQLite receipt":"Local receipt");
  $("receipt-text").textContent=policyText[w.plan]+" "+(c.selects?
    "SQLite returned "+c.returned.length+" matching remote "+(c.returned.length===1?"row.":"rows."):
    "The policy completed this query locally.")+(["InternPool","HybridLRU"].includes(w.plan)?" The current image uses "+(c.before.encoding==="dictionary"?c.before.dictionary_entries+" dictionary entries.":"raw rows."):"")+(w.plan==="HybridLRU" && c.before.partial.length?" Evicted wide lists have sketches for "+c.before.partial.map(k=>"S"+k).join(", ")+".":"");
  $("wire").textContent=c.selects?c.blob+" B payload + "+c.keys+" B source keys + 16 B modeled frame = "+c.exchange+" B":"0 SELECTs · 0 B exchanged";
  $("sql-details").hidden=!c.selects;
  $("statement").textContent=c.sql.join("\n");
  $("bodies").replaceChildren(...c.returned.map(v=>el("p","S"+v.source+" · key 0x"+v.key+" · BLOB 0x"+v.blob)));
}
async function load() {
  const token=++requestId;
  document.querySelectorAll("nav button, nav select, #comparison input").forEach(control=>control.disabled=true);
  try {
    const request=new URL("/api",location.href);request.search=location.search;
    const response=await fetch(request);
    const obj=await response.json();
    if (!response.ok) throw new Error(obj.error);
    if (token!==requestId) return;
    $("error").hidden=true;render(obj);$("open").disabled=false;
  } catch(e) {
    if (token!==requestId) return;
    $("error").hidden=false;$("error").textContent=e.message;
    document.querySelectorAll("nav button, nav select, #comparison input").forEach(control=>control.disabled=false);
  }
}
window.addEventListener("popstate",load);
load();
