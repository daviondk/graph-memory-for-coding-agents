"use strict";

const byId = (id) => document.getElementById(id);
let current, pending = 0;
const request = new URLSearchParams(location.search);
const initial = {
  source: request.get("source") || "archive",
  probe: request.get("probe") || "hit",
  custom: request.get("q")
};

function node(tag, value) {
  const el = document.createElement(tag);
  if (value !== undefined) el.textContent = value;
  return el;
}

function render() {
  const data = current;
  const mode = byId("mode").value;
  const plan = data.methods.find((item) => item.method === mode);
  byId("source").value = data.source;
  byId("engine").textContent = "SQLite " + data.sqlite + " · localhost";
  byId("source-name").textContent = data.source_label;
  byId("provenance").textContent = data.source === "archive"
    ? "Cursor run 1 · source 12 · five archived addresses mapped to 52 bits"
    : "Five invented addresses share their lowest five bits.";
  byId("query").textContent = "0x" + data.query;
  byId("origin").textContent = data.origin;
  byId("q").value = data.query;
  document.querySelectorAll("[data-probe]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.probe === data.probe));
  });
  const slots = data.words.map((word, i) => {
    const card = node("div");
    const match = plan.matching.includes(i);
    card.className = "slot";
    card.dataset.match = String(match);
    const top = node("div");
    top.className = "slot-top";
    top.append(node("b", data.labels[i]), node("span", "slot " + (i + 1)));
    const desc = mode === "Xor" ? "No local tag"
      : "Tag 0x" + plan.tags[i] + (match ? " · matches" : " · differs");
    const tag = node("span", desc);
    tag.className = "tag";
    card.append(top, node("code", word), tag);
    return card;
  });
  byId("slots").replaceChildren(...slots);
  const rows = data.methods.map((item) => {
    const row = node("tr");
    row.dataset.method = item.method;
    row.dataset.active = String(item.method === mode);
    const widths = Array.isArray(item.width) ? "42/41" : String(item.width);
    const matches = item.matching.map((p) => p + 1).join(", ") || "None";
    for (const cell of [item.label, item.sketch_bytes + " B", widths, matches, item.sql,
      item.payload_bytes + " B", item.model_bytes + " B"]) {
      row.append(node("td", cell));
    }
    return row;
  });
  byId("rows").replaceChildren(...rows);
  byId("selected-method").textContent = plan.label;
  const decisions = {
    hit: "SQLite returned a row. The query and reply recover all five addresses in source order.",
    absent: "The local sketch allowed a match. SQLite found no row for this address.",
    local: "No local tag matches. The sketch proves absence and skips the SELECT."
  };
  byId("decision").textContent = decisions[plan.status];
  byId("answer").replaceChildren(...plan.answer.map((id) => {
    const index = data.words.indexOf(id);
    return node("li", data.labels[index] + " · " + id);
  }));
  byId("empty").hidden = plan.answer.length > 0;
  byId("code").textContent = plan.sketch_hex;
  byId("statement").textContent = plan.sql ? data.sql_text : "No SELECT issued";
  byId("blob").textContent = plan.payload_hex === null
    ? (plan.sql ? "No returned row" : "No query issued") : "X'" + plan.payload_hex + "'";
  const steps = data.adaptive_steps;
  const last = steps[steps.length - 1];
  byId("depth").textContent = last.bits + " bits";
  byId("steps").replaceChildren(...steps.map((s) => {
    const step = node("span", s.bits + " bits");
    step.className = "step";
    return step;
  }));
  byId("reason").textContent = last.bits === 8
    ? "The tags reach eight bits. All five positions have distinct tags at this depth."
    : "At " + last.bits + " bits the largest matching group has " + last.largest
      + " positions. Extending once would require " + last.next_bits_needed + " reply bits; the limit is eight.";
  document.body.dataset.ready = data.source + "/" + data.probe + "/" + mode;
}

async function probe(source, preset, custom) {
  const ticket = ++pending;
  const params = new URLSearchParams({source});
  if (custom !== null) params.set("q", custom);
  else params.set("probe", preset);
  try {
    const response = await fetch("/api?" + params);
    const data = await response.json();
    if (ticket !== pending) return;
    if (!response.ok) throw new Error(data.error);
    current = data;
    byId("error").hidden = true;
    history.replaceState(null, "", "/?" + params);
    render();
  } catch (error) {
    if (ticket === pending) {
      byId("error").textContent = error.message || "The local server could not complete this query.";
      byId("error").hidden = false;
    }
  }
}

byId("source").addEventListener("change", (e) => {
  probe(e.target.value, current?.probe || "hit", current?.probe === "custom" ? current.query : null);
});
byId("mode").addEventListener("change", () => { if (current) render(); });
for (const button of document.querySelectorAll("[data-probe]")) {
  button.addEventListener("click", () => probe(byId("source").value, button.dataset.probe, null));
}
byId("custom").addEventListener("submit", (e) => {
  e.preventDefault();
  probe(byId("source").value, null, byId("q").value.trim());
});
probe(initial.source, initial.probe, initial.custom);

