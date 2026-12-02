<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Which files can win when searches are pinned?</title>
<style>
:root{font:16px/1.45 "Segoe UI",Arial,sans-serif;color:#233c39;background:#f8faf8;--green:#164b3c;--rule:#bfd0c5;--mono:Consolas,ui-monospace,monospace}
*{box-sizing:border-box}body{margin:0}main{max-width:1220px;margin:auto;padding:28px 30px}
h1,h2{color:#133c32;font-family:Georgia,serif}h1{font-size:clamp(2rem,4.2vw,3.8rem);letter-spacing:-.043em;line-height:1.04;margin:0}h2{font-size:1.4rem;line-height:1.13;margin:0 0 10px}
p{margin:6px 0}.intro{max-width:900px;margin:12px 0 16px}.examples{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:14px}.examples span{font-size:.86rem;font-weight:650}
button,select{font:inherit;color:inherit;background:white;border:1px solid #9aafa0;border-radius:4px;padding:5px 9px}button{cursor:pointer}button:hover{background:#e5eee7}
button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #257bae;outline-offset:2px}.filters{display:grid;grid-template-columns:1.3fr 1.8fr 1fr 1fr .8fr .9fr;gap:10px;padding:12px;background:#edf3ee;border:1px solid var(--rule);border-radius:5px}
.filters label{font-size:.8rem;font-weight:650}.filters select{display:block;width:100%;margin-top:4px;font:.9rem var(--mono);height:34px}.context,.hint,.note{font-size:.86rem;color:#48625a}.context{margin:7px 0 15px}
.grid{display:grid;grid-template-columns:1.03fr 1fr;gap:15px;align-items:start}.card{min-width:0;background:white;border:1px solid var(--rule);border-radius:5px;padding:18px}
.status{border-left:4px solid #238261;background:#e8f4ed;padding:10px 12px;margin:10px 0}.status[data-state=blocked],.status[data-state=absent]{border-color:#a56538;background:#f8efe5}.status strong{font-size:1.15rem;display:block}.status p{margin:2px 0}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.84rem}th,td{text-align:left;padding:7px 5px;border-bottom:1px solid #dfe7df;vertical-align:top}th{color:#375a48}.mono{font-family:var(--mono)}td button{font:.81rem var(--mono);white-space:nowrap}details{font-size:.88rem;margin-top:12px;border-top:1px solid var(--rule);padding-top:10px}summary{cursor:pointer;font-weight:650}
.event{display:grid;grid-template-columns:94px 1fr;gap:9px;border-top:1px solid #dde7df;padding:8px 0}.switches{display:flex;flex-direction:column;gap:3px}.switches label{font-size:.8rem;white-space:nowrap}.switches input{accent-color:#176948;vertical-align:-2px;margin:0 5px 0 0}.event b{font-size:.88rem}.paths{font:.81rem/1.5 var(--mono);overflow-wrap:anywhere;color:#426055}.paths mark{color:#104a37;background:#d3ebd7;padding:0 1px}.pinned{color:#176948}.tops{display:flex;gap:6px;flex-wrap:wrap}.chip{font:.88rem var(--mono);background:#eff4ef;border:1px solid #bfd4c6;border-radius:3px;padding:4px 7px}.target{font-weight:bold;background:#daeedf}.btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:11px}.btns button{font-size:.84rem}footer{margin-top:14px;font-size:.81rem;color:#536760}
@media(max-width:850px){main{padding:18px 14px}.filters{grid-template-columns:repeat(3,minmax(0,1fr))}.grid{grid-template-columns:1fr}.card{padding:14px}.examples button{font-size:.87rem}}
@media(max-width:480px){.filters{grid-template-columns:repeat(2,minmax(0,1fr))}.event{grid-template-columns:72px 1fr}.examples span{width:100%}td,th{padding:5px 3px}}
</style></head>
<body><main>
<h1>Which files can win when searches are pinned?</h1>
<p class="intro">Pin the searches that must survive. Select a file to find the best and worst positions it can reach, then replay the searches that produce each outcome.</p>
<div class="examples"><span>Real traces</span><button id="early">An earlier search admits F1</button><button id="tie">Pinning a tie changes the winner</button><button id="adverse">A top-three file falls to eighth</button></div>
<section class="filters" aria-label="Trace controls"><label>Dataset<select id="dataset"></select></label><label>Episode<select id="episode"></select></label><label>Through event<select id="end"></select></label><label>Last searches<select id="width"></select></label><label>Depth k<select id="depth"></select></label><label>Episode file<select id="file"></select></label></section>
<p id="context" class="context"></p>
<div class="grid"><section class="card"><h2>Attainable ranks</h2>
<div class="status" id="status" aria-live="polite"><strong id="headline"></strong><p id="explain"></p></div>
<div class="btns" id="bounds" style="margin:8px 0 12px"><button id="bestplay">Replay best</button><button id="worstplay">Replay worst</button><button id="absentplay">Replay absence</button></div><div class="scroll"><table><thead><tr><th>Latest search for file</th><th>Best witness</th><th>Best rank</th><th>Worst rank</th><th>Worst witness</th></tr></thead><tbody id="steps"></tbody></table></div>
<p class="hint">Choose a best or worst witness to replay it. Ranks describe cases where the file is present. Every witness keeps all pinned searches.</p>
<details><summary>Why these ranks are exact</summary><p>Fix the latest retained search containing the file. Keep all pinned searches, then include every optional search up to that point that mentions the file. Dropping other optional searches cannot increase a rival's vote advantage. Restoring a supporting search adds at least as much to the file as to any rival. At a tie, the latest retained mention and the order inside it decide precedence. For the worst rank conditional on that same latest mention, keep every optional search that omits the file and only the selected supporting search in addition to the pins. Compare all feasible latest mentions. A guarantee also requires at least one pinned occurrence so the file cannot disappear.</p></details>
</section><section class="card"><h2>Pin and replay searches</h2><p class="hint">Pinned searches always count. A change to a pin selects the best witness. Use <em>Retain</em> to edit an optional search in the replay.</p>
<div id="events"></div><p id="placed" aria-live="polite"></p><p id="blockers" class="hint"></p><div class="tops" id="top"></div><div class="btns"><button id="all">Retain all</button><button id="none">Clear pins</button></div></section></div>
<footer>Search weights use the original result count. File identifiers are local to each episode. No future agent action is used in this ranking.</footer>
</main><script id="evidence" type="application/json">__EVIDENCE__</script>
<script>__KERNEL__
const data=JSON.parse(document.getElementById("evidence").textContent);
const $=id=>document.getElementById(id);
let pins=new Set(), retained=new Set();
function el(tag,txt){let x=document.createElement(tag);if(txt!==undefined)x.textContent=txt;return x;}
function options(id,items,key){let s=$(id);s.replaceChildren();for(const [v,t] of items){let o=el("option",t);o.value=v;s.append(o);}if(items.some(([v])=>String(v)===String(key)))s.value=String(key);}
function bank(){return data[$("dataset").value].bank;}
function seq(){return bank()[$("episode").value];}
function win(){let end=+$("end").value;return seq().slice(Math.max(0,end-(+$("width").value)),end);}
function episodeOptions(id){options("episode",Object.keys(bank()).map(s=>[s,s]),id);}
function inputs(stop,file){let s=seq();options("end",s.map((e,i)=>[i+1,"E"+e[0]]),stop);options("file",[...new Set(s.flatMap(e=>e[2]))].sort((a,b)=>a-b).map(f=>[f,"F"+f]),file);}
function list(a,prefix){return a.length?a.map(i=>prefix+i).join(", "):"—";}
function applyBest(){let events=win();pins=new Set(events.filter(e=>pins.has(e[0])).map(e=>e[0]));let w=best(witnesses(events,+$("file").value,pins));retained=new Set(w?w.kept:pins);draw();}
function toggle(label,id,checked,disabled,clicked){let item=el("label"),c=el("input");c.type="checkbox";c.checked=checked;c.disabled=disabled;c.setAttribute("aria-label",label+" E"+id);c.onchange=()=>clicked(c.checked);item.append(c,document.createTextNode(label));return item;}
function draw(){
 let e=win(),file=+$("file").value,k=+$("depth").value;
 let rows=witnesses(e,file,pins),bounds=range(e,file,pins,k,rows),w=bounds.low,free=best(witnesses(e,file,new Set()));
 $("context").textContent=Object.keys(bank()).length+" of "+data[$("dataset").value].total+" episodes contain accepted searches. Window: "+e.length+" searches. Pinned: "+list([...pins],"E")+".";
 $("status").dataset.state=bounds.state==="Unreachable"?"blocked":"reachable";
 $("headline").textContent=bounds.state+" · F"+file+" in the top "+k;
 $("explain").textContent=w?"Best rank "+w.rank+", worst rank "+bounds.high.worstRank+" while present. "+(bounds.absent?"Absence is possible.":"A pinned search always retains this file.")+" If all searches were optional, its best rank would be "+free.rank+".":"Every allowed replay omits this file.";
 $("bestplay").disabled=!w;$("worstplay").disabled=!w;$("absentplay").disabled=!bounds.absent;$("bestplay").onclick=()=>{retained=new Set(w.kept);draw();};$("worstplay").onclick=()=>{retained=new Set(bounds.high.worstKept);draw();};$("absentplay").onclick=()=>{retained=new Set(pins);draw();};let body=$("steps");body.replaceChildren();
 for(const r of rows){let tr=el("tr"),cell=el("td"),button=el("button","Use E"+r.id);button.onclick=()=>{retained=new Set(r.kept);draw();};cell.append(button);let adverse=el("td"),wb=el("button","Worst E"+r.id);wb.onclick=()=>{retained=new Set(r.worstKept);draw();};adverse.append(wb);tr.append(cell,el("td",list(r.kept,"E")),el("td",String(r.rank)),el("td",String(r.worstRank)),adverse);body.append(tr);}
 if(!rows.length){let tr=el("tr"),td=el("td","No supporting event");td.colSpan=5;tr.append(td);body.append(tr);}
 let events=$("events");events.replaceChildren();
 for(const [id,n,files] of e){
  let box=el("div"),switches=el("div"),desc=el("div"),line=el("div");box.className="event";switches.className="switches";line.className="paths";
  switches.append(toggle("Pin",id,pins.has(id),false,on=>{if(on)pins.add(id);else pins.delete(id);applyBest();}),toggle("Retain",id,retained.has(id),pins.has(id),on=>{if(on)retained.add(id);else retained.delete(id);draw();}));
  desc.append(el("b","E"+id+"  ·  "+n+(n===1?" file":" files")+", weight 1/"+n));
  files.forEach((f,i)=>{if(i)line.append(document.createTextNode(" · "));line.append(el(f===file?"mark":"span","F"+f));});desc.append(line);box.append(switches,desc);events.append(box);
 }
 let v=vote(e,retained),rank=v.rows.findIndex(([f])=>f===file)+1;
 $("placed").textContent="Replayed rank of F"+file+": "+(rank||"absent")+".";
 let ahead=rank?v.rows.slice(0,rank-1):[],current=rank?v.rows[rank-1][1]:0;$("blockers").textContent=rank?"Higher vote: "+list(ahead.filter(rr=>rr[1]>current).map(rr=>rr[0]),"F")+". Ties ahead: "+list(ahead.filter(rr=>rr[1]===current).map(rr=>rr[0]),"F")+".":"";let top=$("top");top.replaceChildren();v.rows.slice(0,k).forEach(([f,n],i)=>{let chip=el("span",(i+1)+"  F"+f+"  "+fraction(n,v.scale));chip.className="chip"+(f===file?" target":"");top.append(chip);});if(!v.rows.length)top.append(el("span","No retained votes."));
}
function preset(kind){let early=kind!=="tie";$("dataset").value="swe";episodeOptions(early?"68839dff12db8160/0":"65072c20f9ecd593/0");inputs(4,early?1:11);$("width").value=early?"4":"2";$("depth").value=early?"3":"1";pins=new Set(kind==="adverse"?[52,61]:[early?73:109]);applyBest();}
options("dataset",Object.entries(data).map(([v,d])=>[v,d.name]),"swe");options("width",Array.from({length:16},(_,i)=>[i+1,String(i+1)]),4);options("depth",Array.from({length:5},(_,i)=>[i+1,String(i+1)]),3);
$("dataset").onchange=()=>{episodeOptions();inputs();pins.clear();applyBest();};$("episode").onchange=()=>{inputs();pins.clear();applyBest();};
for(const id of ["end","width","file","depth"])$(id).onchange=applyBest;
$("early").onclick=()=>preset("early");$("tie").onclick=()=>preset("tie");$("adverse").onclick=()=>preset("adverse");$("all").onclick=()=>{retained=new Set(win().map(e=>e[0]));draw();};$("none").onclick=()=>{pins.clear();applyBest();};preset("early");
</script></body></html>
