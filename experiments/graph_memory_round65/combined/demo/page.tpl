<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Navigation replay · SWE-agent</title>
<style>
:root{color-scheme:light;--text:#192f34;--muted:#50646a;--line:#cbd6d1;--bg:#f8faf7;--green:#00694e;--light:#e6f0e9;--gold:#805412;--warm:#f6eddc}
*{box-sizing:border-box}body{margin:0;color:var(--text);background:var(--bg);font:15px/1.48 Inter,"Segoe UI",sans-serif}main{max-width:1390px;margin:auto;padding:28px clamp(14px,3.8vw,60px) 42px}h1,h2,h3,p{margin:0}header{border-bottom:1px solid var(--line);padding-bottom:18px}h1{font:500 clamp(31px,4vw,47px)/1.08 Georgia,serif;letter-spacing:-.043em}header p{max-width:87ch;color:var(--muted);margin:8px 0 0}.picker,.report{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:20px;align-items:end}.picker{padding:18px 0;border-bottom:1px solid var(--line)}label.title,h2{display:block;font-weight:650;font-size:16px;margin-bottom:7px}.selectline,.presets,.flags,.targets{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.selectline{flex-wrap:nowrap}button,select{font:inherit;background:white;color:var(--text);border:1px solid #aebfb4;border-radius:4px;padding:6px 9px}button{cursor:pointer}select{min-width:0;max-width:100%;flex:1}.presets button{font-size:13px}.selectline button{flex-shrink:0}button:hover{background:var(--light)}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--green);outline-offset:3px}.counter{font-size:13px;color:var(--muted);margin-top:5px}.report{align-items:stretch;margin:15px 0}.source,.options{border:1px solid var(--line);border-radius:5px;padding:14px 16px;background:white}.source p,.options p,.note{font-size:14px;color:var(--muted)}code,.file{font:13px/1.45 "IBM Plex Mono",Consolas,monospace;overflow-wrap:anywhere;word-break:break-word}.source code{display:block;font-weight:600;margin:6px 0 8px}label.flag{display:inline-flex;align-items:center;gap:7px;padding:4px 8px;background:var(--light);border-radius:3px}.flag input{accent-color:var(--green)}.flags{margin:4px 0 8px}.hintlist{font-size:13px;overflow-wrap:anywhere;margin-top:8px;display:grid;grid-template-columns:6.5em minmax(0,1fr);gap:3px 8px}.hintlist dt,.hintlist dd{margin:0}.hintlist dt{font-weight:600;color:var(--muted)}.candidates{border-top:1px solid var(--line);padding-top:15px}.rankhead{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:8px}.rankhead h2{margin-bottom:0}.score{color:var(--green);font-weight:650;white-space:nowrap}table{width:100%;border-collapse:collapse;table-layout:fixed;margin:8px 0}th,td{text-align:left;vertical-align:top;padding:7px 8px;border-bottom:1px solid var(--line)}th{font-size:13px;color:var(--muted);font-weight:650}th:first-child{width:3.2em}th:last-child{width:8em}tbody tr:nth-child(-n+3){background:#eff4ed}.tag{color:var(--green);font-size:12px;font-weight:650}.observed{background:var(--warm);color:var(--gold);font-weight:600}.targets{padding:9px 0;align-items:flex-start}#gold{max-width:100%;padding:5px 8px;background:var(--warm);color:var(--gold);border-radius:3px}.note{margin-top:5px;max-width:95ch}.top{margin:0;list-style:none;padding:0}
@media(max-width:760px){.picker,.report{grid-template-columns:minmax(0,1fr);gap:10px}.report{margin:10px 0}.source,.options{padding:10px}.picker{padding:12px 0}.presets button{font-size:12px;padding:4px 6px}th,td{padding:6px 4px}th:first-child{width:2em}th:last-child{width:4.7em}code,.file{font-size:11.5px}.source code{font-size:13px}.tag{font-size:11px}}
</style></head><body><main>
<header><a id="back" hidden href="/" style="font-size:13px;color:var(--green)">Back to BugsJS first-read demo</a><h1>Which file does the agent open next?</h1><p>Replay 179 observed file changes on SWE-bench Verified. Compare the next-file ranking with two signals available before the open: imports visible in the first editor window and search results returned since that window.</p></header>
<section class="picker"><div><label class="title" for="case">Observed transition</label><div class="selectline"><button type="button" id="prev" aria-label="Previous transition">‹</button><select id="case"></select><button type="button" id="next" aria-label="Next transition">›</button></div><p class="counter" id="casecounter"></p></div><div><h2>Example transitions</h2><div class="presets" id="presets"></div></div></section>
<section class="report"><div class="source"><h2>First editor window</h2><p id="context"></p><code id="source"></code><p id="timeline"></p><dl class="hintlist"><dt>Search</dt><dd id="searches"></dd><dt>Imports</dt><dd id="imports"></dd></dl></div><div class="options"><h2>Ranking signals</h2><div class="flags"><label class="flag"><input type="checkbox" id="S" checked>Search since read</label><label class="flag"><input type="checkbox" id="I" checked>Imports from first read</label></div><p>The baseline ranks previously visited alternatives by recency, then other files by name and directory similarity. After its protected prefix, up to two distinct suggestions are inserted. Search has priority when both signals are on.</p><p id="guard" style="margin-top:7px"></p></div></section>
<section class="candidates"><div class="rankhead"><h2>Next-file candidates</h2><p id="score" class="score"></p></div><table><thead><tr><th>Rank</th><th>Baseline</th><th>With selected signals</th><th>Source</th></tr></thead><tbody id="rows"></tbody></table><div class="targets"><button type="button" id="reveal">Reveal next open</button><div id="gold" hidden></div></div><p class="note">Ranks refer to the full candidate pool. The shaded rows are the three positions used for Hit@3. These saved trajectories measure next-file prediction.</p></section>
</main><script type="application/json" id="records">/* DATA */</script><script>
"use strict";
const data=JSON.parse(document.getElementById("records").textContent);
const byId=id=>document.getElementById(id);
const file=id=>data.paths[id];
const select=byId("case");
let revealed=false;
if(location.protocol==="http:" || location.protocol==="https:")byId("back").hidden=false;
const actor=x=>x.includes("claude")?"Claude 3.5 Sonnet":"GPT-4";
function evaluateCase(c,search,imports) {
  const hints=[],offsets=new Set();
  for(const [on,items,source] of [[search,c.search,"Search"],[imports,c.imports,"Import"]]){
    if(on)for(const [rank,id] of items){
      if(hints.length<2 && !offsets.has(rank)){hints.push({rank,id,source});offsets.add(rank);}
    }
  }
  const first=c.base.slice(0,c.keep), ordered=[...first,...hints.map(x=>x.id),...c.base.slice(c.keep).filter(x=>!hints.some(h=>h.id===x))].slice(0,8);
  let targetRank=c.targetRank;
  if(targetRank>c.keep){
    const at=hints.findIndex(h=>h.rank===targetRank);
    targetRank=at<0?targetRank+hints.filter(h=>h.rank>targetRank).length:c.keep+1+at;
  }
  return {ordered,firstFive:ordered.slice(0,5),rank:targetRank,hints};
}
window.NavigationReplay={data,evaluateCase};
data.cases.forEach((c,i)=>{const o=document.createElement("option");o.value=i;o.textContent=c.issue+" · "+actor(c.actor)+" · open "+c.targetStep;select.append(o);});
for(const [name,key] of data.examples){const b=document.createElement("button");b.type="button";b.textContent=name;b.addEventListener("click",()=>choose(data.cases.findIndex(c=>c.key===key)));byId("presets").append(b);}
function choose(i){select.selectedIndex=(i+data.cases.length)%data.cases.length;revealed=false;render();}
function render(){
  const i=select.selectedIndex,c=data.cases[i],s=byId("S").checked,a=byId("I").checked, r=evaluateCase(c,s,a);
  byId("casecounter").textContent=(i+1)+" of "+data.cases.length+" transitions";
  byId("context").textContent=c.repo+" · "+actor(c.actor);
  byId("source").textContent=file(c.source);
  byId("timeline").textContent="Window at step "+c.sourceStep+"; ranking immediately before open at step "+c.targetStep+". Step numbers start at zero.";
  const showHints=(h)=>h.length?h.map(v=>file(v[1])+" (baseline #"+v[0]+")").join(" · "):"No eligible suggestion";
  byId("searches").textContent=showHints(c.search);byId("imports").textContent=showHints(c.imports);
  byId("guard").textContent=c.seen+" previously visited alternatives · "+c.keep+" protected positions · "+c.pool.toLocaleString("en-US")+" candidates";
  const sum=data.cases.reduce((v,row)=>{const k=evaluateCase(row,s,a).rank;return v+(k>0&&k<=3?1:0);},0);
  byId("score").textContent=sum+" / "+data.cases.length+" Hit@3 for this setting";
  const table=byId("rows");table.replaceChildren();
  r.ordered.forEach((id,j)=>{
    const tr=document.createElement("tr");const hint=r.hints.find(h=>h.id===id);
    [String(j+1),file(c.base[j]),file(id),j<c.keep?"Protected":hint?hint.source:"Baseline"].forEach((value,k)=>{
      const td=document.createElement("td");td.textContent=value;
      if(k===1||k===2){td.className="file";if(revealed && (k===1?c.base[j]:id)===c.target)td.classList.add("observed");}
      if(k===3)td.className="tag";tr.append(td);
    });table.append(tr);
  });
  const gold=byId("gold");gold.hidden=!revealed;
  gold.textContent=revealed?file(c.target)+" · "+(c.novel?"first visit":"revisit")+" · "+(r.rank?"rank #"+r.rank+(r.rank<=3?" · Hit@3":" · outside top three"):"absent from candidate pool"):"";
  byId("reveal").textContent=revealed?"Hide next open":"Reveal next open";byId("reveal").setAttribute("aria-expanded",String(revealed));
}
select.addEventListener("change",()=>choose(select.selectedIndex));byId("prev").onclick=()=>choose(select.selectedIndex-1);byId("next").onclick=()=>choose(select.selectedIndex+1);
for(const id of ["I","S"])byId(id).addEventListener("change",render);byId("reveal").onclick=()=>{revealed=!revealed;render();};
choose(data.cases.findIndex(c=>c.key===data.examples[0][1]));
</script></body></html>
