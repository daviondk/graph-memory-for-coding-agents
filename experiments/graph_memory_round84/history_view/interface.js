"use strict";

const byId = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
const selection = {
  case: ["old", "multiple", "empty"].includes(query.get("case")) ? query.get("case") : "old",
  scope: query.get("scope") === "latest" ? "latest" : "history",
  plan: ["Fused", "UniformParts", "Adaptive", "PlusByte"].includes(query.get("plan")) ? query.get("plan") : "PlusByte"
};
const methods = {
  "Fused": "The archive searches its file index and returns the complete stored list for each match.",
  "Adaptive": "Small lists fit locally. Five-file lists use tags and a compact reply. Wider lists require the full archived record.",
  "UniformParts": "Small lists fit locally. Wider lists divide 208 tag bits across their files and reconstruct matches from a position-specific reply.",
  "PlusByte": "Small lists fit locally. Wider lists store tags and part of the XOR differences in 26 bytes, then request the missing bits on a match."
};
let sequence = 0;

function element(tag, value, cls) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (cls) node.className = cls;
  return node;
}

function sourceCard(record, target) {
  const card = element("article", undefined, "source");
  const heading = element("div", undefined, "source-head");
  heading.append(element("strong", "S" + record.source));
  const delivery = record.delivery === "local" ? "Client cache" : "SQL archive";
  heading.append(element("span", delivery + " · " + record.width + (record.width === 1 ? " file" : " files")));
  const list = element("ol", undefined, "files");
  list.setAttribute("aria-label", "Files in original search order");
  for (const label of record.files) {
    list.append(element("li", label, label === target ? "target" : ""));
  }
  const details = element("details");
  details.append(element("summary", "52-bit file IDs"), element("code", record.ids.join(" · ")));
  card.append(heading, list, details);
  return card;
}

function showPlans(result) {
  const body = byId("plans");
  const focusName = document.activeElement?.name === "plan" ? document.activeElement.value : null;
  body.replaceChildren();
  for (const plan of result.plans) {
    const row = element("tr");
    row.classList.toggle("chosen", plan.name === result.plan);
    const heading = element("th");
    heading.scope = "row";
    const label = element("label");
    const input = element("input");
    input.type = "radio";
    input.name = "plan";
    input.value = plan.name;
    input.checked = plan.name === result.plan;
    input.addEventListener("change", () => update("plan", plan.name));
    label.append(input, document.createTextNode(plan.name));
    heading.append(label);
    row.append(heading);
    for (const field of ["selects", "rows", "blob_bytes", "key_bytes", "modeled_bytes"]) {
      row.append(element("td", String(plan[field])));
    }
    body.append(row);
    if (focusName === plan.name) input.focus({preventScroll: true});
  }
  byId("method").textContent = methods[result.plan];
}

function render(result) {
  byId("request-title").textContent = "Read " + result.file + " at step " + result.step;
  byId("request-meta").textContent = "File " + result.file_id + " · latest S" + result.latest;
  byId("source-total").textContent = String(result.latest + 1);
  const hits = new Set(result.answer.map(record => record.source));
  const strip = byId("strip");
  strip.replaceChildren();
  strip.setAttribute("aria-label", (result.latest + 1) + " available searches. Scope contains " + result.source_count + ". Latest S" + result.latest +
    ". Returned " + (hits.size ? [...hits].map(i => "S" + i).join(", ") : "none") + ".");
  for (let i = 0; i <= result.latest; i++) {
    const bar = element("b");
    bar.classList.toggle("is-latest", i === result.latest);
    bar.classList.toggle("excluded", result.scope === "latest" && i !== result.latest);
    bar.classList.toggle("is-returned", hits.has(i));
    bar.title = "S" + i + (i === result.latest ? " · latest" : "") + (hits.has(i) ? " · returned" : "");
    strip.append(bar);
  }
  byId("answer-count").textContent = String(result.answer.length);
  const latestText = "S" + result.latest;
  byId("answer-context").textContent = result.scope === "latest"
    ? "Inspecting the latest search, " + latestText + "."
    : "Inspecting every search through " + latestText + ". Files appear in their original order.";
  const list = byId("answer-list");
  list.replaceChildren();
  for (const record of result.answer) list.append(sourceCard(record, result.file));
  if (!result.answer.length) {
    const text = result.scope === "latest"
      ? "The latest search does not contain " + result.file + "."
      : "No search in this prefix contains " + result.file + ".";
    list.append(element("div", text, "empty"));
  }
  showPlans(result);
  byId("workspace").hidden = false;
  byId("workspace").dataset.state = [result.case, result.scope, result.plan].join("/");
  byId("workspace").setAttribute("aria-busy", "false");
  byId("status").textContent = "";
}

async function refresh() {
  const version = ++sequence;
  const params = new URLSearchParams(selection);
  byId("workspace").setAttribute("aria-busy", "true");
  try {
    const response = await fetch("/api?" + params, {cache: "no-store"});
    if (!response.ok) throw new Error("Archive request failed (HTTP " + response.status + ").");
    const data = await response.json();
    if (version === sequence) render(data);
  } catch (error) {
    if (version !== sequence) return;
    byId("workspace").hidden = true;
    byId("workspace").setAttribute("aria-busy", "false");
    byId("status").textContent = error.message || "The archive could not be loaded.";
  }
}

function update(name, value) {
  selection[name] = value;
  const dest = new URL(location.href);
  for (const [k,v] of Object.entries(selection)) dest.searchParams.set(k,v);
  history.replaceState(null, "", dest);
  refresh();
}

byId("example").value = selection.case;
byId("example").addEventListener("change", event => update("case", event.target.value));
for (const input of document.querySelectorAll('input[name="scope"]')) {
  input.checked = input.value === selection.scope;
  input.addEventListener("change", () => update("scope", input.value));
}
refresh();


