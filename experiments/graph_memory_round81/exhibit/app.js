"use strict";
const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const ru = params.get("lang") === "ru";
const t = (en,rus) => ru ? rus : en;
document.documentElement.lang = t("en","ru");
if (ru) {
  for (const n of document.querySelectorAll("[data-ru]")) n.textContent = n.dataset.ru;
  for (const n of document.querySelectorAll("[data-ru-aria]")) n.setAttribute("aria-label",n.dataset.ruAria);
}
const lang = $("language");
lang.textContent = t("Русский","English"); lang.lang = lang.hreflang = t("ru","en");
lang.href = "?lang=" + lang.lang;
let ids = [], state, requested, revision = 0;
const initialControls = ["leader-scene","list-scene","mode","price","worst","apply"];
for (const id of initialControls) $(id).disabled=true;
const bit = (mask,i) => Boolean(mask & (1 << i));
const groupNames = mask => Array.from({length:8},(_,j) => j).filter(j => bit(mask,j)).map(j => "G"+j).join(", ");
const sourceName = g => g < 0 ? t("Fixed","Обязательно") : "G" + g;
function count(n, en, forms) {
  const last = n % 10, tens = n % 100;
  const i = tens>=11 && tens<=14 ? 2 : last===1 ? 0 : last>=2 && last<=4 ? 1 : 2;
  return n+" "+t(en+(n===1?"":"s"),forms[i]);
}
const mentions = n => count(n,"mention",["упоминание","упоминания","упоминаний"]);
const groups = n => count(n,"group",["группа","группы","групп"]);
const units = n => count(n,"unit",["ед.","ед.","ед."]);
const fmt = id => state.aliases[id];
function el(tag, val, cls) {
  const n = document.createElement(tag); if (val !== undefined) n.textContent = val;
  if (cls) n.className = cls; return n;
}
function svg(tag, attrs, value) {
  const n=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
  if (value !== undefined) n.textContent=value; return n;
}

function graph(s) {
  const canvas = $("graph"); canvas.replaceChildren();
  const original = s.full_rank.map(r=>r.id), current=s.current_rank.map(r=>r.id);
  let files = original.slice(0,3);
  if (s.mode === "leader") {
    const worst = s.worlds.find(w=>w.mask===s.worst);
    files = [original[0], (worst ? worst.top : current).find(p=>p!==original[0]) || original[1]];
  }
  const height=Math.max(s.sources.length,files.length)*31+12;
  const colors=["#086f66","#986224","#5164a2"];
  canvas.setAttribute("viewBox","0 0 450 "+height);
  const ys = files.map((_,j)=>height*(j+1)/(files.length+1));
  const max = Math.max(1,...s.sources.flatMap(g=>files.map(p=>g.votes[p]||0)));
  s.sources.forEach((g,i)=>{
    const y=20+31*i, on=g.group<0||bit(s.retained,g.group);
    files.forEach((p,j)=>{
      const votes=g.votes[p]||0; if (!votes) return;
      const path=svg("path",{d:"M106 "+y+" C185 "+y+",240 "+ys[j]+",335 "+ys[j],fill:"none",
        stroke:on?colors[j]:"#849297","stroke-width":1+4*Math.sqrt(votes/max),"stroke-dasharray":on?"none":"5 4",opacity:.78});
      path.append(svg("title",{},sourceName(g.group)+" → "+fmt(p)+" · "+votes+"/"+s.scale));
      canvas.append(path);
    });
    canvas.append(svg("rect",{x:1,y:y-11,width:104,height:22,rx:4,fill:on?"#eff5f3":"#f6f7f7",
      stroke:on?"#a0bcb6":"#aebabc","stroke-dasharray":on?"none":"4 3"}));
    canvas.append(svg("text",{x:8,y:y+4,fill:"#264943"},sourceName(g.group)));
  });
  files.forEach((p,j)=>{
    canvas.append(svg("rect",{x:335,y:ys[j]-11,width:110,height:22,rx:4,stroke:colors[j],fill:"#fff"}));
    canvas.append(svg("text",{x:345,y:ys[j]+4,fill:colors[j],"font-weight":700},fmt(p)));
  });
}

function rankings(s) {
  const body=$("ranking"); body.replaceChildren();
  for (let i=0;i<Math.min(3,s.full_rank.length);i++) {
    const tr=el("tr"); tr.append(el("td",i+1));
    for (const row of [s.full_rank[i],s.current_rank[i]]) {
      const td=el("td");
      if (row) {
        td.append(el("b",fmt(row.id)),el("span",units(row.score),"minor")); td.title=t("Archive ID ","Архивный ID ")+row.id;
      } else td.textContent="—";
      tr.append(td);
    }
    body.append(tr);
  }
  const selected=s.worlds.find(w=>w.mask===s.retained);
  $("world-outcome").textContent=selected.errors?t("Answer changed","Ответ изменился"):t("Answer matches","Ответ совпал");
  $("world-outcome").className=selected.errors?"bad":"good";
  $("ranking-info").textContent=t("One score unit equals 1/","Одна единица равна 1/")+s.scale+t(" of a vote."," голоса.");
  const chips=$("worlds"); chips.replaceChildren();
  for (const w of s.worlds.filter(v=>v.allowed)) {
    const label=(w.errors?t("changed","изменён"):t("matches","совпал"));
    const btn=el("button",w.mask+" · "+label,w.errors?"bad":"good"); btn.dataset.mask=w.mask;
    btn.setAttribute("aria-pressed",w.mask===s.retained);
    btn.title=w.top.map(fmt).join(" › "); chips.append(btn);
  }
  const r=s.current_rank;
  let note=t("Select a mask to inspect its ranking.","Нажмите на маску, чтобы проверить порядок файлов.");
  for (let i=0;i<Math.min(r.length-1,2);i++) if (r[i].score===r[i+1].score) {
    note=fmt(r[i].id)+t(" wins the tie with "," выигрывает ничью у ")+fmt(r[i+1].id)+t(" on last-mention keys "," по меткам последних упоминаний ")+r[i].last+" > "+r[i+1].last+"."; break;
  }
  $("tie-info").textContent=note;
}

function controls(s) {
  const body=$("sources"); body.replaceChildren();
  for (const g of s.sources) {
    const tr=el("tr"), name=el("td");
    name.append(el("b",sourceName(g.group)),el("span",g.events.map(i=>"E"+i).join(", "),"minor"));
    tr.append(name,el("td",g.price));
    for (const key of ["protected","retained"]) {
      const td=el("td"), box=el("input"); box.type="checkbox"; box.dataset.group=g.group; box.dataset.key=key;
      box.checked=g.group<0||bit(s[key],g.group);
      box.disabled=g.group<0||(key==="retained"&&bit(s.protected,g.group));
      box.setAttribute("aria-label",(key==="protected"?t("Protect ","Защитить "):t("Keep ","Оставить "))+sourceName(g.group));
      td.append(box); tr.append(td);
    }
    body.append(tr);
  }
}
function route(s) {
  return {id:s.id,mode:s.mode,price:s.price,protected:s.protected,retained:s.retained};
}
function render(s,url) {
  const focus=document.activeElement?.dataset;
  for (const id of initialControls) $(id).disabled=false;
  state=s; requested=route(s);
  const q = new URLSearchParams({...requested,lang:t("en","ru")});
  history.replaceState(null,"","?"+q);
  q.set("lang",t("ru","en")); lang.href="?"+q;
  $("mode").value=s.mode; $("price").value=s.price;
  $("leader-scene").setAttribute("aria-pressed",s.id===ids[0]); $("list-scene").setAttribute("aria-pressed",s.id===ids[1]);
  $("raw").href=url;
  $("archive").textContent="SWE-rebench · run 4 · "+s.id.split("-")[1].slice(0,8)+" · "+groups(s.sources.length-1);
  const safe=s.failures===0;
  $("verdict-card").className=safe?"safe":"";
  $("verdict").textContent=safe?t("Guaranteed","Гарантия подтверждена"):t("A counterexample exists","Найден контрпример");
  $("explain").textContent=safe ?
    t("The answer holds in all ","Ответ сохраняется во всех ")+s.compatible+t(" allowed worlds."," допустимых состояниях.") :
    t("Worlds that change the answer: ","Состояния, меняющие ответ: ")+s.failures+" / "+s.compatible+".";
  $("worst").disabled=safe||s.worst===s.retained;
  const o=s.optimum, price=s.price==="groups"?groups:mentions, key=s.price;
  $("optimum").textContent=price(o[key])+(o.mask?" · "+groupNames(o.mask):"");
  if (s.id===ids[1]) {
    $("compare").textContent=t("Membership costs ","Сохранение состава стоит ")+price(s.contract_optima.set[key])+t(", exact order costs ",", сохранение порядка стоит ")+price(s.contract_optima.ordered[key])+".";
  } else {
    $("compare").textContent=t("Additional cost above the fixed source (","Добавочная цена сверх обязательного источника (")+mentions(s.fixed_price)+").";
  }
  $("apply").disabled=s.protected===o.mask;
  $("world-mask").textContent=t("Protected ","Защита ")+s.protected+t(" · retained "," · оставлено ")+s.retained;
  $("budget").textContent=t("Current protection adds ","Текущая защита добавляет ")+mentions(s.protection_price)+".";
  graph(s); rankings(s); controls(s);
  if(focus?.key) $("sources").querySelector('[data-group="'+focus.group+'"][data-key="'+focus.key+'"]')?.focus({preventScroll:true});
  $("raw-files").textContent=t("Archive IDs for this window: ","Архивные ID окна: ")+s.full_rank.map(r=>fmt(r.id)+" = "+r.id).join(", ")+".";
  $("error").hidden=true;
}
function error() { $("error").hidden=false; $("error").textContent=t("Could not load this query. Check the window and both masks.","Не удалось загрузить запрос. Проверьте окно и обе маски."); }
async function load(args) {
  const n=++revision; requested=args; const url="/api/query?"+new URLSearchParams(args);
  try {const response=await fetch(url); if(!response.ok) throw Error(); const s=await response.json(); if(n===revision) render(s,url);}
  catch {if(n===revision) error();}
}
const example = i => ({id:ids[i],mode:i?"set":"leader",price:"mentions",protected:i?3:0,retained:i?3:0});
$("leader-scene").onclick=()=>load(example(0)); $("list-scene").onclick=()=>load(example(1));
$("mode").onchange=e=>load({...requested,mode:e.target.value}); $("price").onchange=e=>load({...requested,price:e.target.value});
$("worst").onclick=()=>load({...requested,retained:state.worst});
$("apply").onclick=()=>load({...requested,protected:state.optimum.mask,retained:state.optimum.mask});
$("worlds").onclick=e=>{if(e.target.dataset.mask!==undefined)load({...requested,retained:Number(e.target.dataset.mask)});};
$("sources").onchange=e=>{
  const box=e.target, key=box.dataset.key, mask=1<<Number(box.dataset.group);
  const val=box.checked?requested[key]|mask:requested[key]&~mask;
  const next={...requested,[key]:val}; next.retained|=next.protected; load(next);
};
async function start() {
  const res=await fetch("/api/catalog"); if(!res.ok) throw Error();
  ids=(await res.json()).scenes;
  const q=example(params.get("id")===ids[1]?1:0);
  for (const k of Object.keys(q)) if(params.has(k))q[k]=params.get(k);
  if(params.has("protected")&&!params.has("retained"))q.retained=q.protected;
  await load(q);
}
start().catch(error);
