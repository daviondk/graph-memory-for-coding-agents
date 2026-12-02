<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Navigation replay · SWE-agent</title>
<style>
:root{color-scheme:light;--text:#192f34;--muted:#50646a;--line:#cbd6d1;--bg:#f8faf7;--green:#00694e;--light:#e6f0e9;--gold:#805412;--warm:#f6eddc}*{box-sizing:border-box}body{margin:0;color:var(--text);background:var(--bg);font:15px/1.45 Inter,"Segoe UI",sans-serif}main{max-width:1390px;margin:auto;padding:20px clamp(14px,3.8vw,60px) 42px}h1,h2,p{margin:0}header{border-bottom:1px solid var(--line);padding-bottom:14px}h1{font:500 clamp(31px,4vw,47px)/1.09 Georgia,serif;letter-spacing:-.043em}header p,.note{max-width:98ch;color:var(--muted);margin:7px 0}.picker,.report{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:18px}.picker,.report{margin:12px 0}.picker{align-items:end}label,h2{display:block;font-weight:650;font-size:15px;margin-bottom:5px}.line,.flags,.targets,.rankhead{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.line{flex-wrap:nowrap}.source,.options{border:1px solid var(--line);border-radius:5px;padding:12px 14px;background:white}button,select{font:inherit;background:white;color:var(--text);border:1px solid #aebfb4;border-radius:4px;padding:6px 9px}button{cursor:pointer}select{min-width:0;max-width:100%}.line select{flex:1}.flags label span{display:block;color:var(--muted);font-size:13px;font-weight:500}.presets button,#back,#casecounter{font-size:13px}#back,.score,.tag{color:var(--green)}button:hover{background:var(--light)}:focus-visible{outline:2px solid var(--green);outline-offset:3px}.source code,.file{font:13px/1.45 "IBM Plex Mono",Consolas,monospace;overflow-wrap:anywhere;word-break:break-word}.source code{display:block;font-weight:600;margin:5px 0}.source p,.options p,.note{font-size:14px;color:var(--muted)}dl{margin:7px 0 0;display:grid;grid-template-columns:4em minmax(0,1fr);gap:2px 6px;font-size:13px}dt,dd{margin:0;overflow-wrap:anywhere}dt,.score{font-weight:650}.rankhead{justify-content:space-between}.score{white-space:nowrap}table{width:100%;border-collapse:collapse;table-layout:fixed;margin:6px 0}th,td{text-align:left;vertical-align:top;padding:6px 7px;border-bottom:1px solid var(--line)}th{font-size:13px;color:var(--muted)}th:first-child{width:3.2em}th:last-child{width:7em}tbody tr:nth-child(-n+3){background:#eff4ed}.tag{font-size:12px;font-weight:600}.observed,#gold{background:var(--warm);color:var(--gold);font-weight:600}.targets{padding:7px 0}#gold{overflow-wrap:anywhere;max-width:100%;padding:5px}.panelhead{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin-top:12px}.panelhead label{margin:0}.presets{display:flex;gap:4px;flex-wrap:wrap}.store{margin-top:12px;border-top:1px solid var(--line);padding-top:7px;font-size:13px;color:var(--muted)}
@media(max-width:760px){.picker,.report{grid-template-columns:minmax(0,1fr);gap:8px}.source,.options{padding:9px}.presets button{font-size:12px}th,td{padding:5px 3px}th:first-child{width:2em}th:last-child{width:4.7em}.file{font-size:11.5px}.tag{font-size:11px}}
</style></head><body><main>
<header><a id="back" hidden href="/">Back to BugsJS first-read replay</a><h1>Which file does the agent open next?</h1><p>Replay a next-file prediction using the last editor window and the searches already returned. Reveal the subsequent open to check the rank.</p><div class="panelhead"><label for="panel">Issue panel</label><select id="panel"><option value="old">Earlier issues (179 transitions)</option><option value="new" selected>Held-out issues (175 transitions)</option></select></div></header>
<section class="picker"><div><label for="case">Observed transition</label><div class="line"><button id="prev" aria-label="Previous transition">‹</button><select id="case"></select><button id="next" aria-label="Next transition">›</button></div><p id="casecounter"></p></div><div><h2>Example transitions</h2><div class="presets" id="presets"></div></div></section>
<section class="report"><div class="source"><h2>Prediction inputs</h2><p id="context"></p><code id="source"></code><p id="timeline"></p><dl><dt>Search</dt><dd id="searches"></dd><dt>Imports</dt><dd id="imports"></dd></dl></div><div class="options"><h2>Ranking signals</h2><div class="flags"><label><span>Search memory</span><select id="S"><option value="off">Off</option><option value="fresh" selected>Since last file change</option><option value="retained">Retain across files</option></select></label><label><span>Import evidence</span><select id="I"><option value="off">Off</option><option value="real" selected>Observed imports</option><option value="fake">Rank-matched placebo</option></select></label></div><p>The baseline ranks visited files by recency, then by path similarity. Up to two suggestions follow the protected prefix. Search has priority.</p><p id="guard"></p></div></section>
<section><div class="rankhead"><h2>Predicted next-file ranking</h2><p id="score" class="score"></p></div><table><thead><tr><th>Rank</th><th>Baseline</th><th>With selected signals</th><th>Source</th></tr></thead><tbody id="rows"></tbody></table><div class="targets"><button id="reveal">Reveal observed next open</button><div id="gold" hidden></div></div><p class="note">Ranks refer to the full pool. Shading marks the first three positions.</p><p id="storage" class="store"></p><details id="cf"><summary>Can the stored forecast answer a different query?</summary><p class="note" id="cf-context"></p><div class="flags"><label><span>Record to read</span><select id="record"><option value="joint">Combined answer only</option><option value="complete">Both channel alternatives</option></select></label><label><span>Replay query</span><select id="mask"><option value="2">Imports only</option><option value="1">Search only</option><option value="3">Both signals</option><option value="0">Baseline</option></select></label></div><p id="cf-result"></p><p class="note" id="cf-totals"></p></details></section>
</main><script type="application/json" id="records">/* DATA */</script><script>
"use strict";
const panels=JSON.parse(document.getElementById("records").textContent);
const el=id=>document.getElementById(id);
const actor=x=>x.includes("claude")?"Claude 3.5 Sonnet":"GPT-4";
let data,shown=false;
if(location.protocol==="http:" || location.protocol==="https:")el("back").hidden=false;
function evaluateCase(c,search,imports){
  const hints=[],offsets=new Set();
  for(const [mode,source] of [[search,"Search"],[imports,imports==="fake"?"Placebo":"Import"]]){
    if(mode==="off")continue;
    for(const [rank,id] of c[mode])if(hints.length<2 && !offsets.has(rank)){hints.push({rank,id,source});offsets.add(rank);}
  }
  const first=c.base.slice(0,c.keep), ordered=[...first,...hints.map(x=>x.id),...c.base.slice(c.keep).filter(x=>!hints.some(h=>h.id===x))].slice(0,8);
  let rank=c.targetRank;
  if(rank>c.keep){const n=hints.findIndex(h=>h.rank===rank);rank=n<0?rank+hints.filter(h=>h.rank>rank).length:c.keep+1+n;}
  return {ordered,firstFive:ordered.slice(0,5),rank,hints};
}
window.NavigationReplay={panels,evaluateCase};
function choose(i){el("case").selectedIndex=(i+data.cases.length)%data.cases.length;shown=false;render();}
function changePanel(){
  const key=el("panel").value;data=panels[key];const list=el("case"),presets=el("presets");
  list.replaceChildren();presets.replaceChildren();
  data.cases.forEach((c,i)=>list.add(new Option(c.issue+" · "+actor(c.actor)+" · open "+c.targetStep,i)));
  for(const [name,id] of data.examples){let b=document.createElement("button");b.textContent=name;b.onclick=()=>choose(data.cases.findIndex(c=>c.key===id));presets.append(b);}
  el("S").value="fresh";el("I").value="real";choose(data.cases.findIndex(c=>c.key===data.examples[0][1]));
}
const fmt=n=>n.toLocaleString("en-US");
function renderProjection(){
  const item=data.counterfactual;
  el("cf").hidden=!item;
  if(!item)return;
  const ex=item.example,mask=Number(el("mask").value);
  const evaluate=(s,a)=>{
    const moves=Array.from(new Set([...(mask&1?s:[]),...(mask&2?a:[])])).slice(0,2);
    const ids=Array.from({length:Math.min(ex.pool,ex.depth)},(_,i)=>i+1);
    return [...ids.slice(0,ex.keep),...moves,...ids.slice(ex.keep).filter(i=>!moves.includes(i))].slice(0,ex.depth);
  };
  const expected=evaluate(ex.search,ex.imports),fromRecord=el("record").value==="joint"?ex.retained:[ex.search,ex.imports];
  const reconstructed=evaluate(...fromRecord);
  el("cf-context").textContent="Saved forecast in "+item.trajectory.split("/")[0]+" · "+actor(item.trajectory)+" · first window "+ex.source+" · before possible next action "+ex.step+". Numbers below are original baseline positions.";
  el("cf-result").textContent="Original top three: ["+expected.join(", ")+"] · Reconstructed: ["+reconstructed.join(", ")+"]";
  el("cf-totals").textContent="Across "+fmt(item.states)+" forecast steps, full records store "+item.full+" references. Preserving all four queries takes "+item.complete+". Keeping only the combined answer takes "+item.joint+" and changes an alternative result at "+item.mismatches+" steps.";
}
function render(){
  const pos=el("case").selectedIndex,c=data.cases[pos],s=el("S").value,a=el("I").value,r=evaluateCase(c,s,a),file=id=>data.paths[id];
  el("casecounter").textContent=(pos+1)+" of "+data.cases.length+" transitions";
  el("context").textContent=c.repo+" · "+actor(c.actor);el("source").textContent=file(c.source);
  el("timeline").textContent="First editor window at step "+c.sourceStep+". Prediction immediately before step "+c.targetStep+" (zero-based).";
  const hint=mode=>mode==="off"?"Disabled":c[mode].length?c[mode].map(v=>file(v[1])+" (#"+v[0]+" baseline)").join(" · "):"No eligible suggestion";
  el("searches").textContent=hint(s);el("imports").textContent=hint(a);
  el("guard").textContent=c.seen+" previously visited alternatives · "+c.keep+" protected · "+fmt(c.pool)+" candidates";
  const hit=data.cases.reduce((v,row)=>{const k=evaluateCase(row,s,a).rank;return v+(k>0&&k<=3?1:0);},0);
  el("score").textContent=hit+" / "+data.cases.length+" Hit@3 for this setting";
  const tbody=el("rows");tbody.replaceChildren();
  r.ordered.forEach((id,j)=>{let tr=document.createElement("tr");let h=r.hints.find(v=>v.id===id);
    [String(j+1),file(c.base[j]),file(id),j<c.keep?"Protected":h?h.source:"Baseline"].forEach((value,k)=>{
      let td=document.createElement("td");td.textContent=value;
      if(k===1||k===2){td.className="file";if(shown&&(k===1?c.base[j]:id)===c.target)td.classList.add("observed");}
      if(k===3)td.className="tag";tr.append(td);});tbody.append(tr);});
  el("gold").hidden=!shown;el("gold").textContent=shown?file(c.target)+" · "+(c.novel?"first visit":"revisit")+" · "+(r.rank?"rank #"+r.rank+(r.rank<=3?" · Hit@3":" · outside top three"):"absent from candidate pool"):"";
  el("reveal").textContent=shown?"Hide observed next open":"Reveal observed next open";el("reveal").setAttribute("aria-expanded",String(shown));
  renderProjection();
  el("storage").hidden=el("panel").value!=="new";const t=data.timeline;
  if(t)el("storage").textContent="Stored forecast history (recent-search policy): "+fmt(t.forecasts)+" forecast steps across "+t.traces+" traces. "+t.versions+" distinct successive versions. SQLite bytes: "+fmt(t.bytes)+" for versioned records, "+fmt(t.snapshotBytes)+" for per-step snapshots.";
}
el("record").onchange=renderProjection;el("mask").onchange=renderProjection;
el("panel").onchange=changePanel;el("case").onchange=()=>choose(el("case").selectedIndex);
el("prev").onclick=()=>choose(el("case").selectedIndex-1);el("next").onclick=()=>choose(el("case").selectedIndex+1);
for(const id of ["I","S"])el(id).onchange=render;el("reveal").onclick=()=>{shown=!shown;render();};changePanel();
</script></body></html>
