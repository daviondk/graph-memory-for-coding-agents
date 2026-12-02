"use strict";
const element = id => document.getElementById(id);
const pageParams = new URLSearchParams(location.search);
const english = pageParams.get("lang") === "en";
const text = (ru, en) => english ? en : ru;
function setLanguageLink(params) {
  const link = element("language");
  link.href = "?" + new URLSearchParams({...params, lang:text("en","ru")});
  link.textContent = text("English","Русский");
  link.lang = link.hreflang = text("en","ru");
  link.setAttribute("aria-label",text("Switch to English","Переключить на русский"));
}
if (english) {
  document.documentElement.lang = "en";
  for (const item of document.querySelectorAll("[data-en]")) {
    const label = Array.from(item.childNodes).find(n => n.nodeType === Node.TEXT_NODE && n.textContent.trim());
    label.textContent = item.dataset.en;
  }
  for (const item of document.querySelectorAll("[data-en-aria]")) item.setAttribute("aria-label",item.dataset.enAria);
}
setLanguageLink({});
let state;
let requestNumber = 0;
let intent = {};
let catalog;

function node(tag, value, css) {
  const n = document.createElement(tag);
  if (value !== undefined) n.textContent = value;
  if (css) n.className = css;
  return n;
}
function svg(tag, attrs, value) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k,v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (value !== undefined) n.textContent = value;
  return n;
}
function plural(k, forms) {
  const n = k % 100;
  return forms[n >= 11 && n <= 14 ? 2 : k % 10 === 1 ? 0 : k % 10 >= 2 && k % 10 <= 4 ? 1 : 2];
}
const count = (k, ru, singular) => k + " " + text(plural(k,ru), k === 1 ? singular : singular + "s");
const groups = k => count(k, ["группа","группы","групп"], "group");
const mentions = k => count(k, ["упоминание","упоминания","упоминаний"], "mention");
const scoreUnits = k => k + text(" ед.", k === 1 ? " unit" : " units");
const groupName = i => i < 0 ? text("Закреплено","Fixed sources") : "G" + i;
const maskText = (m, n) => Array.from({length:n}, (_,i) => i).filter(i => m & (1 << i)).map(groupName).join(", ");
const file = id => state?.aliases?.[id] || "F" + id;

function graph(s) {
  const canvas = element("graph");
  canvas.replaceChildren();
  const width = 498, step = 38, height = s.sources.length * step + 14;
  canvas.setAttribute("viewBox", [0,0,width,height].join(" "));
  const targets = [
    {key:"leader", id:s.leader, y:height * .32, color:"#945313", fill:"#fbefdf", label:text("Исходный лидер","Original leader")},
    {key:"rival", id:s.rival, y:height * .70, color:"#00766e", fill:"#e3f3ef", label:text("Конкурент","Rival")}
  ];
  const max = Math.max(1, ...s.sources.flatMap(row => [row.leader,row.rival]));
  for (const [i,row] of s.sources.entries()) {
    const y = 22 + i * step;
    for (const t of targets) {
      const votes = row[t.key];
      if (!votes) continue;
      const edge = svg("path", {d:"M134 " + y + " C224 " + y + ",275 " + t.y + ",355 " + t.y,
        fill:"none", stroke:row.retained ? t.color : "#7f8e93", opacity:row.retained ? .73 : .55,
        "stroke-width":1.3 + 5.2 * Math.sqrt(votes/max), "stroke-dasharray":row.retained ? "none" : "5 4"});
      edge.append(svg("title",{},groupName(row.group)+" — "+file(t.id)+text(", вклад ",", contribution ")+votes+"/"+s.scale));
      canvas.append(edge);
    }
    canvas.append(svg("rect",{x:5,y:y-12,width:124,height:24,rx:4,
      fill:row.retained ? "#f0f4f4" : "#f7f8f8",stroke:row.retained ? "#b5c5c8" : "#b9c3c6",
      "stroke-dasharray":row.retained ? "none" : "4 3"}));
    canvas.append(svg("text",{x:13,y:y+4.5,fill:row.retained ? "#263e48" : "#65767b","font-size":13},
      groupName(row.group)));
    canvas.append(svg("circle",{cx:132,cy:y,r:3.2,fill:row.retained ? "#477079" : "#949fa2"}));
  }
  for (const t of targets) {
    canvas.append(svg("rect",{x:355,y:t.y-20,width:139,height:40,rx:5,fill:t.fill,stroke:t.color}));
    canvas.append(svg("text",{x:365,y:t.y-2,fill:t.color,"font-size":16,"font-weight":700},file(t.id)));
    canvas.append(svg("text",{x:365,y:t.y+13,fill:t.color,"font-size":12.5},t.label));
  }
}

function scoreCell(row) {
  const td = node("td");
  td.append(node("strong", row ? text("№ ","Rank ") + row.rank : text("Отсутствует","Absent")),
            node("small", scoreUnits(row?.score ?? 0)));
  return td;
}

function draw(s, url) {
  const focused = document.activeElement?.dataset?.group;
  state = s;
  intent = {id:s.id, rival:s.rival, mask:s.mask, objective:s.objective};
  setLanguageLink(intent);
  for (const id of ["example-rank","example-price","window","rival","objective"]) element(id).disabled = false;
  element("error").hidden = true;
  element("window").value = s.id;
  element("objective").value = s.objective;
  element("example-rank").setAttribute("aria-pressed",s.id === catalog.default && s.rival === catalog.rival);
  element("example-price").setAttribute("aria-pressed",s.id === catalog.phase && s.rival === catalog.phase_rival);
  const units = s.objective === "groups" ? groups : mentions;
  const rivals = element("rival");
  rivals.replaceChildren(...s.rivals.map(r =>
    new Option(file(r.file) + (r.minimum === null ? text(" · обгон недостижим"," · cannot overtake") : " · " + units(r.minimum)), r.file)));
  rivals.value = s.rival;
  const possible = s.minimum !== null;
  const witness = possible ? maskText(s.witness,s.groups) : "";
  element("minimum").textContent = possible ? units(s.minimum) + " · " + witness : text("Обгон недостижим","Overtaking is impossible");
  const a = s.alternatives;
  let explanation = "";
  if (possible && s.min_price_at_min_count > a.mentions.mentions) {
    explanation = text("При минимуме групп наименьшая цена — ","With the fewest groups, the lowest cost is ") + mentions(s.min_price_at_min_count) +
      text(". Отзыв ",". Withdrawing ") + maskText(a.mentions.mask,s.groups) + text(" снижает её до "," lowers it to ") + a.mentions.mentions + ".";
  } else if (possible) {
    explanation = text("Цена предложенного отзыва — ","This withdrawal costs ") + mentions(a[s.objective].mentions) + ".";
  }
  element("tradeoff").textContent = explanation;
  element("proof").textContent = text("SQLite проверил все ","SQLite checked all ") + s.verified_worlds + text(" наборов сохранённых источников."," combinations of retained sources.");
  element("apply").disabled = !possible || s.mask === s.witness;
  element("apply").textContent = possible && s.mask === s.witness ? text("Свидетель применён","Witness applied") : text("Применить свидетель","Apply witness");
  element("reset").disabled = s.mask === 0;
  element("event-count").textContent = count(s.events, ["событие","события","событий"], "event");
  graph(s);
  element("unit").textContent = text("Одна единица счёта равна 1/","One score unit equals 1/") + s.scale + text(" голоса."," of a vote.");
  const positions = element("positions");
  positions.replaceChildren();
  for (const [id,label,style] of [[s.leader,text("Лидер","Leader"),"id-lead"],[s.rival,text("Конкурент","Rival"),"id-rival"]]) {
    const tr = node("tr"), name = node("td");
    name.append(node("strong",file(id),style), node("small",label));
    if (s.aliases[id]) name.title = text("Архивный ID ","Archive ID ") + id;
    tr.append(name, scoreCell(s.before.find(x => x.file === id)), scoreCell(s.after.find(x => x.file === id)));
    positions.append(tr);
  }
  let verdict = file(s.rival) + text(" пока уступает "," ranks below ") + file(s.leader);
  if (!s.after.some(row => row.file === s.rival)) verdict = file(s.rival) + text(" отсутствует в сохранённых выдачах"," is absent from the retained results");
  if (s.ahead) verdict = file(s.rival) + text(" обогнал "," overtook ") + file(s.leader);
  element("verdict").textContent = verdict;
  element("verdict").className = "verdict" + (s.ahead ? " ahead" : "");
  const winner = s.after[0];
  element("top").textContent = text("Первое место сейчас у ","First place goes to ") + file(winner.file) + " (" + scoreUnits(winner.score) + ").";
  element("mask").textContent = text("Маска отзыва ","Withdrawal mask ") + s.mask + " · " + mentions(s.current_price);
  element("leader-col").textContent = file(s.leader) + text(", ед.",", units");
  element("rival-col").textContent = file(s.rival) + text(", ед.",", units");
  const sources = element("source-table");
  sources.replaceChildren();
  for (const row of s.sources) {
    const tr = node("tr"), td = node("td"), label = node("label"), box = node("input");
    box.type = "checkbox"; box.checked = row.retained; box.disabled = row.group < 0;
    box.dataset.group = String(row.group);
    box.setAttribute("aria-label",text("Сохранить ","Keep ") + groupName(row.group));
    label.append(box, document.createTextNode(groupName(row.group)));
    td.append(label);
    if (!row.retained) tr.className = "dropped";
    tr.append(td, node("td",row.events.map(i => "E"+i).join(", ")), node("td",row.price ?? "—"),
              node("td",row.leader), node("td",row.rival));
    sources.append(tr);
  }
  if (focused !== undefined) sources.querySelector('[data-group="' + focused + '"]')?.focus({preventScroll:true});
  const body = element("all-ranks");
  body.replaceChildren(...s.after.map(r => {
    const tr = node("tr");
    const name = s.aliases[r.file] ? file(r.file) + " · " + r.file : file(r.file);
    for (const val of [r.rank,name,r.score,r.latest]) tr.append(node("td",val));
    return tr;
  }));
  element("raw").setAttribute("href", url);
}

function alertError(error) {
  const e = element("error"); e.hidden = false; e.textContent = error.message;
}
async function load(params) {
  intent = params;
  const query = new URLSearchParams(params);
  if (english) query.set("lang","en");
  const serial = ++requestNumber, url = "/api/world?" + query;
  try {
    const res = await fetch(url), answer = await res.json();
    if (serial !== requestNumber) return;
    if (!res.ok) throw new Error(answer.error);
    draw(answer,url);
  } catch (e) {
    if (serial === requestNumber) alertError(e instanceof TypeError ? new Error(text("Не удалось загрузить окно.","Could not load the window.")) : e);
  }
}
element("window").addEventListener("change", e => load({id:e.target.value,mask:0,objective:element("objective").value}));
element("rival").addEventListener("change", e => load({id:element("window").value,rival:e.target.value,mask:0,objective:element("objective").value}));
element("objective").addEventListener("change", e => load({...intent,objective:e.target.value}));
element("example-rank").addEventListener("click", () => load({id:catalog.default,rival:catalog.rival,mask:0,objective:"groups"}));
element("example-price").addEventListener("click", () => load({id:catalog.phase,rival:catalog.phase_rival,mask:0,objective:"groups"}));
element("apply").addEventListener("click", () => load({...intent,mask:state.witness}));
element("reset").addEventListener("click", () => load({...intent,mask:0}));
element("source-table").addEventListener("change", e => {
  if (e.target.type !== "checkbox") return;
  const bit = 1 << Number(e.target.dataset.group);
  load({...intent,mask:e.target.checked ? intent.mask & ~bit : intent.mask | bit});
});
async function start() {
  const res = await fetch("/api/catalog");
  if (!res.ok) throw new Error(text("Не удалось открыть реестр окон.","Could not load the window catalog."));
  catalog = await res.json();
  element("window").replaceChildren(...catalog.windows.map(w => {
    const family = {"moatless":"Moatless","codestory":"CodeStory"}[w.family] || w.family;
    const code = w.id === catalog.phase ? "a36f6233" : w.id.slice(6,14);
    return new Option(family + " · " + code + " · " + count(w.files,["файл","файла","файлов"],"file"), w.id);
  }));
  const initial = {id:catalog.default,rival:catalog.rival,mask:0,objective:"groups"};
  for (const key of Object.keys(initial)) if (pageParams.has(key)) initial[key] = pageParams.get(key);
  await load(initial);
}
start().catch(e => alertError(e instanceof TypeError ? new Error(text("Не удалось открыть реестр окон.","Could not load the window catalog.")) : e));
