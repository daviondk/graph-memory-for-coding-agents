"""English, loopback-only exhibit for the fixed-width ordered source codec."""
import argparse
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, urlsplit

from engine import HERE, SOURCE, scenario, unpack

NAMES = {"xor": "XOR + ordinal", "literal": "Literal, omit #0", "fused": "Fused archive"}
CHOICES = {"retained": "Retained address", "omitted": "Omitted address", "miss": "Miss"}
EXPLANATIONS = {
    "omitted": "F8 was omitted from the literal cache. Matching the missing word returns a row with an empty BLOB. The ordinal index returns byte 00, which means position zero.",
    "retained": "F32 is already in the literal cache. The literal decoder still needs the missing first ID, so SQL returns its seven-byte span. The ordinal index returns byte 02.",
    "miss": "F33 is absent from this source. Every SELECT returns no row; the caller receives an empty list. No decoder treats a missing row as position zero.",
}


def page(selected):
    s = scenario(selected)
    entries = s["plans"]
    choices = "".join(
        f'<a href="/?case={key}" data-choice="{key}" aria-current="{"true" if key==selected else "false"}">'
        f'{label}<small>F{dict(SOURCE["reads"])[step]} · Read {step}</small></a>'
        for key, label in CHOICES.items() for step in (SOURCE["selected"][key],))
    query_alias = f'F{s["path"]}'
    addresses = "".join(
        f'<li class="{"match" if file["alias"] == query_alias else ""}"><small>#{i}</small>'
        f'<b>{file["alias"]}</b><code>{file["address"]}</code></li>' for i, file in enumerate(s["files"]))
    plans, details, stores = [], [], []
    for r in entries:
        key = r["plan"]
        row_text = "1 row" if r["row"] else "no row"
        detail = ("No row" if not r["row"] else
                  ("Empty BLOB" if not r["payload_bytes"] else f'BLOB · {r["payload_bytes"]} B'))
        wire = "—" if not r["row"] else ("X''" if not r["payload_bytes"] else "X'" + r["payload_hex"] + "'")
        plans.append(f'<tr data-plan="{key}"><th scope="row">{NAMES[key]}</th><td>{row_text}</td>'
                     f'<td><strong>{r["payload_bytes"]}</strong></td><td>{r["response_with_status"]}</td>'
                     f'<td>{r["roundtrip_model"]}</td><td>{r["caller_bytes"]}</td></tr>')
        details.append(f'<article data-inspect="{key}"><h4>{NAMES[key]} <span>{detail}</span></h4>'
                       f'<pre>{escape(r["sql"])}</pre><p>Bindings <code>{escape(json.dumps(r["bindings"]))}</code></p>'
                       f'<p>Returned <code class="payload">{escape(wire)}</code></p>'
                       f'<p>SQLite plan <code>{escape(" · ".join(r["access"]))}</code></p></article>')
        stores.append(f'<tr data-store="{key}"><th scope="row">{NAMES[key]}</th><td>{r["client_bytes"]}</td>'
                      f'<td>{r["archive_bytes"]}</td><td>{r["posting_count"]}</td><td>{r["key_model"]}</td>'
                      f'<td>{r["ordinal_bytes"]}</td><td>{r["page_bytes"]:,}</td></tr>')
    hit = entries[0]["row"]
    output = " → ".join(file["alias"] for file in s["files"]) if hit else "Empty list []"
    deltas = [0, *unpack(bytes.fromhex(entries[0]["client_hex"]), 4)]
    if hit:
        j = int(entries[0]["payload_hex"], 16)
        worked = (f'For this Read, j = {j}. <code>{s["query"]} XOR {deltas[j]:013x} = '
                  f'{s["files"][0]["address"]}</code> recovers F8. XOR that anchor with the four retained differences to recover the remaining IDs.')
    else:
        worked = "For this Read there is no ordinal, so the decoder returns the empty list."
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>One byte, five addresses | Query lab</title>
<link rel="stylesheet" href="/style.css"></head><body><main>
<header><span>DATABASE QUERY LAB</span><span>ORDERED PROVENANCE</span></header>
<h1>Can one byte restore five addresses?</h1>
<p class="lead">With four 52-bit words in cache, ask whether one file belongs to an archived search. On a hit, recover all five IDs in their original order.</p>
<section class="source" aria-labelledby="source-heading"><div class="section-head"><h2 id="source-heading">The archived search</h2><span>CursorRead1 · source 12 · five 52-bit IDs</span></div>
<ol class="addresses">{addresses}</ol>
<p class="hint">#0 is the first position. F labels are original anonymous IDs; the 13 hex digits are their study addresses.</p></section>
<section aria-labelledby="query-heading"><div class="section-head"><h2 id="query-heading">Choose a recorded Read</h2><span>Relative to the literal cache</span></div>
<nav aria-label="Recorded Read queries">{choices}</nav>
<div class="result" data-case="{selected}"><small>SHARED CALLER OUTPUT · {"HIT" if hit else "MISS"}</small>
<strong id="answer">{output}</strong><p>{EXPLANATIONS[selected]}</p></div></section>
<section aria-labelledby="bytes-heading"><div class="section-head"><h2 id="bytes-heading">What SQLite sent back</h2><span>One SELECT per plan · sizes in bytes</span></div>
<div class="scroll"><table><thead><tr><th>Plan</th><th>SQL result</th><th>BLOB</th><th>+ status¹</th><th>Round trip¹</th><th>Caller</th></tr></thead>
<tbody>{''.join(plans)}</tbody></table></div><p class="hint">BLOB is measured from the returned SQLite value. Caller is the packed ordered answer. ¹ Model adds one status byte; round trip also charges request fields.</p></section>
<details id="queries"><summary>Inspect the executed SELECTs and returned hex</summary>{''.join(details)}
<p class="hint">A 52-bit literal spans 6½ bytes. SQL returns seven bytes for the missing word; the decoder uses its first 13 hex digits. The final nibble belongs to the next retained word.</p></details>
<details id="storage"><summary>Compare cache and index storage</summary>
<p>XOR keeps four 52-bit differences from the first address. Literal keeps the last four addresses and omits #0. Both use 26 packed bytes. Fused has no client cache.</p>
<div class="scroll"><table><thead><tr><th>Plan</th><th>Client B</th><th>Archive B</th><th>Postings</th><th>Key B¹</th><th>Ordinal B</th><th>DB bytes</th></tr></thead><tbody>{''.join(stores)}</tbody></table></div>
<p>Four XOR words in position order <code>{' · '.join(f'{v:013x}' for v in deltas[1:])}</code>.</p>
<p class="hint">¹ Each posting models 8 source bytes + 7 address bytes. Ordinal B is the measured sum of ordinal BLOB lengths. DB bytes are SQLite pages for this one-source database, including its schema. Empty-schema footprints for XOR, literal and fused are {', '.join(format(v['empty_schema_bytes'],',') for v in entries)} bytes respectively. Client bytes are external to SQLite. Logical fields and physical pages are separate measures.</p>
<p>The round-trip model charges 8 bytes per source key, 7 for a transmitted query ID, 2 for the omitted-word position on literal reads, and 1 status byte. Here position zero is compiled into literal SQL; the study model still charges its position field.</p></details>
<details id="proof"><summary>Why the ordinal needs only three bits</summary>
<p>With five distinct IDs, cache four differences Δᵢ = x₀ XOR xᵢ and take Δ₀ = 0. For a hit at position j, x₀ = q XOR Δⱼ, so xᵢ = x₀ XOR Δᵢ for every position. Five possible positions require three fixed bits, returned here as one BLOB byte.</p>
<p>{worked}</p>
<p>For a fixed q there are 5 × (2⁵² − 1) × (2⁵² − 2) × (2⁵² − 3) × (2⁵² − 4) possible ordered positive sources. Four 52-bit cache words and two reply bits cannot distinguish them all. The bound assumes every distinct 52-bit tuple is possible and conditions on a hit. It excludes status, query traffic and the server index.</p></details>
<details id="history"><summary>Where these files and Reads came from</summary>
<p>Held-out CursorRead1 session <code>{s['session']}</code>, project <code>{SOURCE['project']}</code>, task <code>{SOURCE['task']}</code>. Source 12 uses zero-based indexing. Its native ordered result was [8, 13, 32, 29, 19]. The following recorded Reads were F32 at 96, F8 at 103, F13 at 105, F33 at 112 and F13 at 115.</p>
<p>This example was selected because all three cases occurred against one source. The historical agent opened files; this exhibit replays those recorded targets as provenance queries. The omission of position zero was learned on separate Claude training projects. The published address mapping is a bijection modulo 2⁵².</p></details>
<footer>Source-level demonstration · SQLite executed locally</footer></main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        params = parse_qs(url.query, keep_blank_values=True)
        selected = params.get("case", ["omitted"])
        if set(params) - {"case"} or len(selected) != 1 or selected[0] not in CHOICES:
            self.send_error(400, "Invalid query case")
            return
        if url.path == "/":
            content, mime = page(selected[0]).encode(), "text/html; charset=utf-8"
        elif url.path == "/api":
            content, mime = json.dumps(scenario(selected[0])).encode(), "application/json"
        elif url.path == "/style.css":
            content, mime = (HERE / "style.css").read_bytes(), "text/css; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def server(port):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=8783)
    with server(cli.parse_args().port) as http:
        print(f"Open http://127.0.0.1:{http.server_port}/", flush=True)
        http.serve_forever()
