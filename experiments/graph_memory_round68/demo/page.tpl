<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Search event memory · Claude Code</title>
<style>
:root{color-scheme:light;--ink:#172e32;--muted:#465a60;--line:#c6d3d0;--paper:#f7f9f6;--green:#00694e;--amber:#9a5312}*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.45 Inter,"Segoe UI",sans-serif}main{max-width:1280px;margin:auto;padding:25px clamp(14px,4.3vw,60px) 55px}
h1,h2,h3,p{margin:0}header{border-bottom:1px solid var(--line);padding-bottom:17px}h1{font:500 clamp(31px,4.2vw,50px)/1.07 Georgia,serif;letter-spacing:-.043em}
header p,.note,.meta,small{color:var(--muted)}header p{max-width:88ch;margin-top:8px}.grid,.cards{display:grid;gap:12px}.inputs{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:16px;margin:17px 0 11px}
label,h2,.label{font-weight:650}label{display:block}h2{font-size:19px;margin:14px 0 7px}h3{font-size:16px;font-weight:650}.line{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
select,button{font:inherit;border:1px solid #aebfb4;background:white;color:var(--ink);border-radius:4px;padding:6px 9px;min-width:0}button{cursor:pointer}button:hover{background:#e8f0ea}:focus-visible{outline:2px solid var(--green);outline-offset:3px}
#state{width:100%;margin-top:5px}.line button{font-size:13px}.selects{display:flex;align-items:end;gap:15px;flex-wrap:wrap;margin:8px 0 12px}.selects label{font-size:13px;color:var(--muted)}.selects select{display:block;margin-top:3px;color:var(--ink);font-size:14px}
.events{display:flex;align-items:center;flex-wrap:wrap;gap:9px;min-height:37px}.events label{padding:5px 9px;background:#edf2ed;color:var(--ink);border-radius:3px;font-weight:550;cursor:pointer}.events input{accent-color:var(--green)}.meta{font-size:13px;margin:4px 0 0}.note{font-size:14px;margin:7px 0}
.cards{grid-template-columns:repeat(3,minmax(0,1fr));margin:7px 0 11px}.card{background:white;border:1px solid var(--line);padding:11px 14px;border-radius:4px}.card.exact{border-top:3px solid var(--green);padding-top:9px}.card.different{border-top:3px solid #a76820;padding-top:9px}
.order{font:600 clamp(21px,2.7vw,34px)/1.2 "IBM Plex Mono",Consolas,monospace;letter-spacing:-.075em;margin:8px 0 4px;overflow-wrap:anywhere}.status{font-size:14px;color:var(--green)}.different .status{color:var(--amber)}
.sub{display:block;color:var(--muted);font-size:13px;margin-top:4px}.eventTable{overflow-x:auto}table{border-collapse:collapse;table-layout:fixed;width:100%;font-size:14px}th,td{text-align:left;vertical-align:top;border-bottom:1px solid var(--line);padding:7px 6px;overflow-wrap:anywhere}
th{color:var(--muted);font-size:13px}th:first-child{width:13%}th:nth-child(2){width:15%}th:nth-child(3){width:11%}th:nth-child(4){width:37%}td:nth-child(n+3){font-family:Consolas,monospace}.section{border-top:1px solid var(--line);padding-top:2px;margin-top:14px}
@media(max-width:720px){main{padding-top:16px}.inputs,.cards{grid-template-columns:1fr;gap:9px}.inputs{margin:12px 0}.cards{grid-template-columns:repeat(3,minmax(0,1fr));gap:4px}.card{padding:7px}.card.exact,.card.different{padding-top:5px}.order{font-size:18px}.card h3{font-size:13px}.status,.sub,th,td{font-size:11.5px}.selects{gap:7px}.selects label{font-size:12px}.selects select{font-size:12px;padding:4px}th:first-child{width:15%}th:nth-child(2){width:17%}th:nth-child(3){width:12%}th:nth-child(4){width:31%}}
</style></head>
<body><main><header><h1>Retract a search observation</h1><p>Replay file recommendations at 528 Claude Code transitions. Withdraw a completed search, then compare what three different memory records can reconstruct.</p></header>
<section class="inputs"><div><label for="state">Transition</label><select id="state"></select><p class="meta" id="meta"></p></div><div><span class="label">Examples</span><div class="line" id="presets" style="margin-top:5px"></div></div></section>
<div class="selects"><label>Search memory<select id="window"><option value="fresh">Since current read</option><option value="retained">Retain across files</option></select></label><label>When an event is withdrawn<select id="rule"><option value="drop">Leave its slot empty</option><option value="refill">Restore the preceding history</option></select></label><label>Low-cost record<select id="cheap"><option value="winners">Original search winners only</option><option value="active_only">Current window only</option></select></label></div>
<section><span class="label">Withdraw search events</span><div class="events" id="events"></div></section>
<section class="section"><h2>Next-file recommendations</h2><p class="note">Each number is a file’s position in the original baseline for this transition. The three numbers are shown in predicted reading order.</p>
<div class="cards"><article class="card"><h3>Full event record</h3><p class="order" id="full-ranks"></p><p class="status">Reference ranking</p><p class="sub" id="before"></p></article>
<article class="card exact"><h3>Exact compact record</h3><p class="order" id="compact-ranks"></p><p class="status" id="compact-status"></p><p class="sub" id="counts"></p></article>
<article class="card" id="cheap-card"><h3>Low-cost record</h3><p class="order" id="cheap-ranks"></p><p class="status" id="cheap-status"></p><p class="sub" id="cheap-detail"></p></article></div>
<p class="meta" id="guard"></p></section>
<section><h2>Recorded evidence</h2><p class="note">A file in an event receives one vote divided by the original result length. Ties favor the most recent mention. Empty cells contain no eligible references.</p>
<div class="eventTable"><table><thead><tr><th>Search result line</th><th>After withdrawal</th><th>Vote per file</th><th>Full candidate ranks</th><th>Compact candidate ranks</th></tr></thead><tbody id="evidence"></tbody></table></div><p class="meta" id="contract"></p></section>
</main><script type="application/json" id="data">/* DATA */</script><script>/* RANKING */</script><script>
"use strict";
const D=JSON.parse(document.getElementById("data").textContent), R=window.RetractionReplay;
const el=id=>document.getElementById(id);
const keys=Object.keys(D.cases.fresh).sort();
let mask=0;
function selected(){return D.cases[el("window").value][el("state").value];}
function ids(view){return view.join(" → ")||"Empty pool";}
function showEvents(c){
  const area=el("events");area.replaceChildren();
  const hot=c.events.slice(c.cold);
  if(!hot.length){area.textContent="No completed searches in this window.";return;}
  hot.forEach((v,i)=>{const label=document.createElement("label"),b=document.createElement("input");b.type="checkbox";b.value=v[0];b.checked=Boolean(mask&(1<<i));
    b.onchange=()=>{mask^=(1<<i);render(false);};label.append(b,document.createTextNode(" Line "+v[0]));area.append(label);});
}
function render(refreshEvents=true){
  const c=selected(),refill=el("rule").value==="refill",cheap=el("cheap").value;
  if(refreshEvents)showEvents(c);
  const a=R.score(c,mask,refill,"full"),b=R.score(c,mask,refill,"compact"),z=R.score(c,mask,refill,cheap),prior=R.score(c,0,false,"full");
  el("meta").textContent="Source Read at log line "+c.source+". Session, episode and transition index identify the selected observation.";
  el("full-ranks").textContent=ids(a.combined);el("compact-ranks").textContent=ids(b.combined);el("cheap-ranks").textContent=ids(z.combined);
  el("before").textContent="Before withdrawal: "+ids(prior.combined);
  const same=(x,y)=>x.length===y.length&&x.every((p,i)=>p===y[i]);
  el("compact-status").textContent=same(a.combined,b.combined)?"Matches the full record":"Different from full";
  const ok=same(a.combined,z.combined);el("cheap-status").textContent=ok?"Matches the full record":"Different from full";el("cheap-card").classList.toggle("different",!ok);
  el("counts").textContent=c.compact.reduce((s,p)=>s+p.length,0)+" of "+c.events.reduce((s,p)=>s+p[2].length,0)+" event–file links retained";
  el("cheap-detail").textContent=cheap==="winners"?"Re-vote among the two original search winners.":"Keep all current event links. Discard evicted events.";
  el("guard").textContent=c.n.toLocaleString("en-US")+" files · "+c.h+" protected positions · "+c.width+" available search slots · import ranks "+(c.imports.join(", ")||"none");
  const table=el("evidence");table.replaceChildren();const active=new Set(a.which);
  c.events.forEach((v,i)=>{let kind=i<c.cold?(active.has(i)?"Restored":"In archive"):active.has(i)?"Retained":"Withdrawn";
    const tr=document.createElement("tr");[String(v[0]),kind,"1/"+v[1],v[2].join(", "),c.compact[i].join(", ")].forEach(t=>{const td=document.createElement("td");td.textContent=t;tr.append(td);});table.append(tr);});
  el("contract").textContent="Supported queries use the first three file recommendations, with or without imports. The next action after an actual intervention was not observed.";
}
function preset(p){
  el("state").value=p.key;el("window").value=p.mode;el("rule").value=p.refill?"refill":"drop";el("cheap").value=p.cheap;
  const c=selected(),index=c.events.slice(c.cold).findIndex(e=>e[0]===p.drop);mask=1<<index;render();
}
for(const k of keys)el("state").add(new Option(k.replaceAll("/"," / "),k));
for(const p of D.presets){const b=document.createElement("button");b.type="button";b.textContent=p.label;b.onclick=()=>preset(p);el("presets").append(b);}
for(const id of ["state","window"])el(id).onchange=()=>{mask=0;render();};
for(const id of ["rule","cheap"])el(id).onchange=render;
preset(D.presets[0]);
</script></body></html>
