<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Which files can reach the top k?</title>
<style>
:root{font:16px/1.45 "Segoe UI",Arial,sans-serif;color:#142e33;background:#f8faf8;--border:#c1d0ca;--ink:#10352e;--accent:#10614d;--warm:#834622;--mono:Consolas,ui-monospace,monospace}
*{box-sizing:border-box}body{margin:0}main{max-width:1180px;margin:auto;padding:28px 30px 34px}h1{font:600 clamp(2.2rem,4.5vw,4.15rem)/1.07 Georgia,serif;letter-spacing:-.043em;margin:0;color:var(--ink)}h2{font:600 1.36rem/1.2 Georgia,serif;margin:0 0 12px;color:var(--ink)}p{margin:7px 0}.intro{max-width:850px;margin:12px 0 20px;color:#3a5250;line-height:1.55}.presets,.filters,.tops{display:flex;gap:8px;flex-wrap:wrap}.presets{align-items:center;margin-bottom:16px}.presets>span{font-size:.87rem;font-weight:650;margin-right:3px}select,button{font:inherit;color:inherit;background:white;border:1px solid #99afa6;border-radius:4px;padding:5px 9px}button{cursor:pointer}button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #2773a5;outline-offset:2px}button:hover{background:#e8f2ed}.filters{display:grid;grid-template-columns:1.3fr 1.65fr 1fr 1fr .8fr .9fr;background:#edf3ee;border:1px solid var(--border);padding:13px;border-radius:5px;gap:10px}.filters label{font-size:.82rem;font-weight:650}.filters select{margin-top:4px;width:100%;min-width:0;font: .9rem var(--mono);height:34px}.context{font-size:.82rem;color:#48615d;margin:8px 0 15px}
.workspace{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}.card{border:1px solid var(--border);border-radius:5px;background:#fff;padding:18px;min-width:0}.status{border-left:4px solid var(--accent);padding:10px 12px;background:#eaf5ee;margin:8px 0 12px}.status[data-ready="false"]{border-color:var(--warm);background:#faf0e8}.status strong{display:block;color:var(--ink);font-size:1.15rem}.status p{color:#37534d;margin:3px 0 0;font-size:.92rem}.caption,.small{font-size:.85rem;color:#465c59}.top{background:#edf4f1;border:1px solid #c7dad0;border-radius:3px;padding:4px 8px;font-family:var(--mono)}.top.selected{background:#d4ecdc;border-color:#50936d;font-weight:bold}.top small{color:#36544b;margin-left:4px}.code{font: .85rem var(--mono);overflow-wrap:anywhere}.subline{margin:10px 0;font-size:.9rem}.eventrow{display:grid;grid-template-columns:auto 1fr;gap:8px;border-top:1px solid #dde7e0;padding:7px 0;margin:0;align-items:baseline}.eventrow input{accent-color:var(--accent);margin:0}.eventrow span{overflow-wrap:anywhere}.eventrow strong{display:block;font-size:.88rem}.eventrow .paths{font:.81rem/1.55 var(--mono);color:#445c55}.eventrow mark{color:#074a38;background:#d1ead6;border-radius:2px;padding:0 2px}.tblwrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.84rem}th,td{text-align:left;padding:7px 5px;border-bottom:1px solid #dfe8e2;vertical-align:top}th{color:#315248}td button{font: .79rem var(--mono);white-space:nowrap}td.rankcell{font-family:var(--mono)}details{margin-top:13px;border-top:1px solid var(--border);padding-top:10px;font-size:.9rem}summary{cursor:pointer;font-weight:650}footer{margin-top:16px;color:#506460;font-size:.82rem}
@media(max-width:840px){main{padding:20px 16px}.filters{grid-template-columns:repeat(3,minmax(0,1fr))}.workspace{grid-template-columns:1fr}.card{padding:14px}}@media(max-width:450px){.filters{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}.presets button{font-size:.82rem}.presets>span{width:100%}main{padding:16px 10px}.workspace{gap:9px}td,th{padding:6px 3px}}
</style></head>
<body><main>
<h1>Which files can reach the top <i>k</i>?</h1>
<p class="intro">A coding agent has seen several file searches. Withdraw any of them and the ranking can change. Select a file to find its best attainable position and inspect the searches that prove it.</p>
<div class="presets"><span>Trace examples</span><button id="collective" type="button">Two searches lift one file</button><button id="changing" type="button">Different files win the tie</button></div>
<section class="filters" aria-label="Trace controls">
<label>Dataset<select id="dataset"></select></label><label>Episode<select id="episode"></select></label>
<label>Through event<select id="end"></select></label><label>Last searches<select id="width"></select></label>
<label>Depth k<select id="depth"></select></label><label>Episode file<select id="file"></select></label>
</section><p id="context" class="context"></p>
<div class="workspace"><section class="card"><h2>Best attainable rank</h2>
<div class="status" id="status" aria-live="polite"><strong id="headline"></strong><p id="explain"></p></div>
<div class="tblwrap"><table><thead><tr><th>Latest search supporting the file</th><th>Retain searches</th><th>Files tying ahead</th><th>Rank</th></tr></thead><tbody id="steps"></tbody></table></div>
<p class="caption">Choose a search in the first column to apply that certificate. Each row has its own set of tied files.</p>
<details><summary>Why these ranks are exact</summary><p>Fix the last retained search that contains the selected file. Retaining every earlier search that contains the file maximizes its vote margin against each rival. Dropping every other search also helps or preserves that margin. A surviving rival ties the file only if it occurs in every retained search. Within this tie, the order in the latest retained search decides which files rank ahead. Taking the best row covers every possible choice of searches.</p></details>
</section><section class="card"><h2>Replay selected searches</h2><p class="caption">Each listed file receives one vote divided by the original result count. Toggle a search to recompute the displayed ranking.</p>
<div id="events"></div><p id="placed" class="subline" aria-live="polite"></p><div id="top" class="tops" aria-label="Ranked files"></div>
<button type="button" class="small" id="all" style="margin-top:12px">Keep all searches</button></section></div>
<footer>File IDs are stable within each episode. This view explains possible rankings under search withdrawal. The next file opened by the agent is not used to compute them.</footer>
</main><script id="evidence" type="application/json">__EVIDENCE__</script>
<script>__RANK_JS__
const data=JSON.parse(document.getElementById("evidence").textContent);
const $=id=>document.getElementById(id);
let selected=new Set();
function options(id,values,value) {
 const s=$(id);s.replaceChildren();
 for(const [key,caption] of values){const el=document.createElement("option");el.value=String(key);el.textContent=caption;s.append(el);}
 if(values.some(([key])=>String(key)===String(value))) s.value=String(value);
}
function sequence(){return data[$("dataset").value].bank[$("episode").value];}
function windowEvents(){const end=Number($("end").value);return sequence().slice(Math.max(0,end-Number($("width").value)),end);}
function el(tag,txt){const n=document.createElement(tag);if(txt!==undefined)n.textContent=txt;return n;}
function episodeOptions(id) {
 const bank=data[$("dataset").value].bank;
 options("episode",Object.keys(bank).map(s=>[s,s.length>19?s.slice(0,15)+"…":s]),id);
}
function traceOptions(end,file) {
 const seq=sequence();
 options("end",seq.map((e,i)=>[i+1,"E"+e[0]]),end);
 const files=[...new Set(seq.flatMap(e=>e[2]))].sort((a,b)=>a-b);
 options("file",files.map(p=>[p,"F"+p]),file);
}
function chooseBest() {
 const es=windowEvents(),steps=certificates(es,Number($("file").value)),best=bestStep(steps);
 selected=new Set(best?best.active:es.map(e=>e[0]));draw();
}
function draw(){
 const es=windowEvents(),p=Number($("file").value),k=Number($("depth").value);
 const panel=data[$("dataset").value], steps=certificates(es,p),best=bestStep(steps);
 const state=best===null?"absent":best.rank<=k?"reachable":"blocked";
 $("context").textContent=Object.keys(panel.bank).length+" of "+panel.total+" episodes contain accepted file searches. Current window: "+es.length+" of "+sequence().length+" searches in this episode.";
 $("status").dataset.ready=String(state==="reachable");
 $("headline").textContent=state==="absent"?"F"+p+" is absent from this window.":state==="reachable"?"F"+p+" can reach rank "+best.rank+".":"F"+p+" cannot enter the top "+k+".";
 $("explain").textContent=state==="absent"?"Every subset gives this file zero votes.":state==="reachable"?"Its best position is attained using "+best.active.map(e=>"E"+e).join(" + ")+".":"Best possible rank: "+best.rank+". At every possible latest supporting search, at least "+k+" tied file"+(k===1?" ranks":"s rank")+" ahead.";
 const tbody=$("steps");tbody.replaceChildren();
 for(const s of steps){const row=el("tr");const c=el("td"),btn=el("button","Use E"+s.id);btn.type="button";btn.addEventListener("click",()=>{selected=new Set(s.active);draw()});c.append(btn);row.append(c);
 row.append(el("td",s.active.map(x=>"E"+x).join(", ")),el("td",s.before.length?s.before.map(f=>"F"+f).join(", "):"None"),el("td",String(s.rank)));tbody.append(row);}
 if(!steps.length){const rr=el("tr"),c=el("td","No supporting event");c.colSpan=4;rr.append(c);tbody.append(rr);}
 const box=$("events");box.replaceChildren();
 for(const [id,n,files] of es){const lab=el("label");lab.className="eventrow";const cb=el("input");cb.type="checkbox";cb.checked=selected.has(id);cb.setAttribute("aria-label","Retain E"+id);cb.addEventListener("change",()=>{if(cb.checked)selected.add(id);else selected.delete(id);draw()});
 const desc=el("span");desc.append(el("strong","E"+id+"  ·  "+n+" files, weight 1/"+n));const line=el("span");line.className="paths";
 files.forEach((f,i)=>{if(i)line.append(document.createTextNode(" · "));line.append(el(f===p?"mark":"span","F"+f));});desc.append(line);lab.append(cb,desc);box.append(lab);}
 const rankingNow=ranking(es,selected),pos=rankingNow.rows.findIndex(([f])=>f===p);
 $("placed").textContent=pos<0?"Current rank of F"+p+": absent.":"Current rank of F"+p+": "+(pos+1)+".";
 const top=$("top");top.replaceChildren();
 rankingNow.rows.slice(0,k).forEach(([f,n],i)=>{const chip=el("span",(i+1)+"  F"+f);chip.className="top"+(f===p?" selected":"");chip.append(el("small",fraction(n,rankingNow.scale)));top.append(chip);});
 if(!rankingNow.rows.length)top.append(el("span","No retained votes."));
}
function preset(name){const c=name==="collective"?["d224d385dc51ecd6/0",3,12]:["65072c20f9ecd593/0",4,12];
 $("dataset").value="swe";episodeOptions(c[0]);traceOptions(c[1],c[2]);$("width").value="3";$("depth").value="1";chooseBest();}
options("dataset",Object.entries(data).map(([k,v])=>[k,v.name]),"swe");
options("width",Array.from({length:16},(_,i)=>[i+1,String(i+1)]),3);
options("depth",Array.from({length:5},(_,i)=>[i+1,String(i+1)]),1);
$("dataset").onchange=()=>{episodeOptions();traceOptions();chooseBest()};
$("episode").onchange=()=>{traceOptions();chooseBest()};
for(const id of ["end","width","depth","file"])$(id).onchange=chooseBest;
$("collective").onclick=()=>preset("collective");$("changing").onclick=()=>preset("changing");
$("all").onclick=()=>{selected=new Set(windowEvents().map(x=>x[0]));draw()};
preset("collective");
</script></body></html>
