"""Verify the four-page paper against public traces, SQLite measurements and demo receipts."""
import argparse
import gzip
import json
import re
from hashlib import sha256
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
INPUTS = {}


def read(relative):
    path = ROUND / relative
    raw = path.read_bytes()
    INPUTS[relative] = sha256(raw).hexdigest()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def table_row(tex, label, values):
    suffix = " & ".join(str(v) for v in values)
    assert f"{label} & {suffix}" + r"\\" in tex, (label, values)


def verify(render):
    tex = (HERE / "paper.tex").read_text(encoding="utf-8")
    claude = read("event_retraction/claude/results.json.gz")
    seal = read("event_retraction/claude/seal.json")
    assert [seal[k] for k in ("states", "episodes", "sessions")] == [528, 210, 208]
    methods = [
        ("Return original answer", "unchanged"),
        ("Clear all search evidence", "clear_search"),
        ("Delete every old winner touched", "drop_if_mentioned"),
        ("Revote among original two winners", "revote_old_winners"),
        ("Full or joint compact record", "event_bank"),
    ]
    singles = [claude[key]["scopes"]["single"] for key in ("fresh", "stale")]
    table_row(tex, "Single-event interventions", [c["n"] for c in singles])
    for label, method in methods:
        table_row(tex, label, [c["methods"][method]["combined_top3_errors"] for c in singles])
    assert [c["backfill_changes_top3"] for c in singles] == [6, 15]
    assert [claude[k]["cost"]["with_spare"] for k in ("fresh", "stale")] == [2, 32]

    swe = read("event_retraction/audit.json")["scopes"]
    assert [(swe[k]["restricted_errors"], swe[k]["single"]) for k in ("fresh", "stale")] == [(0, 96), (1, 514)]
    bank = read("event_retraction/bank.json.gz")
    assert (sum(map(bool, bank.values())), sum(map(len, bank.values()))) == (107, 2481)
    packed = read("archive/projection-results.json")
    controls = [
        ("All original memberships", "full"), ("Optimized for withdrawal only", "hot"),
        ("Optimized for refill only", "refill"), ("Optimize hot and cold records separately", "separate_parts"),
        ("Union of rule-specific optima", "merged_solutions"), ("All support for possible winners", "winner_union"),
        ("Optimize jointly for both rules", "joint"),
    ]
    for label, name in controls:
        control = packed["Claude-Code-retained"]["methods"][name]
        table_row(tex, label, [control["stored_edges"], control["wrong_states"]])
    assert all(c["counts"]["unproven_versions"] == 0 for c in packed.values())
    assert packed["Claude-Code-fresh"]["methods"]["joint"]["stored_edges"] == 109
    assert packed["Claude-Code-fresh"]["methods"]["full"]["stored_edges"] == 275
    synth = read("archive/projection-audit.json")["synthetic"]["counts"]
    assert (synth["merged_solutions_wrong"], synth["trials"]) == (11, 360)
    visible = read("output_only/results.json")
    for item in visible.values():
        assert item["methods"]["greedy"]["edges"] == item["methods"]["output_min"]["edges"]
    assert visible["Claude-Code-retained"]["methods"]["greedy"]["edges"] == 201
    assert visible["SWE-agent-retained"]["methods"]["output_min"]["edges"] == 40
    assert packed["SWE-agent-retained"]["methods"]["joint"]["stored_edges"] == 41

    cost = read("sql_index/results.json")
    sql_labels = {"normalized": "Normalized SQL aggregation", "packed_full": "Packed full graph",
                  "packed_minimum": "Packed compact graph", "material_rows": "Rows per mask and rule",
                  "material_packed": "Materialized block per version"}
    for mode, label in sql_labels.items():
        plan = cost["plans"][mode]
        assert plan["timed"]["requests_timed"] == 58560
        table_row(tex, label, [plan["file_bytes"] // 1024, plan["timed"]["p50_us"], plan["timed"]["p95_us"]])
    assert (cost["requests"], cost["page_bytes"], cost["cache_kib"]) == (5856, 4096, 4096)
    assert [round(cost["plans"][k]["median_prepare_ms"], 2) for k in
            ("packed_minimum", "packed_full", "material_packed")] == [7.17, 1.27, 10.53]
    pairs = read("sql_index/diagnostics.json")["paired_block_ratios"]
    assert [pairs[k]["blocks_faster"] for k in
            ("packed_minimum/packed_full", "material_packed/packed_minimum")] == [8, 10]
    gate = read("archive/gate-results.json")["claude"]
    reads = lambda key: gate[key]["scopes"]["refill/single"]
    fields = ("nonempty_event_reads", "bound_event_reads", "nonempty_path_references", "bound_path_references")
    assert [reads("stale")[k] for k in fields] == [33, 27, 174, 158]
    assert [reads("fresh")[k] for k in fields[:2]] == [6, 6]

    transfer = read("transfer_plan/mimo/results.json")
    views = read("transfer_plan/mimo/views.json.gz")
    rows = [(v["target"], before, after) for v in views if v["reserve"] is not None
            for _, before, after in v["pairs"]]
    relevant = [len(rows), sum(a != b for _, a, b in rows),
                sum(t in a for t, a, _ in rows), sum(t in b for t, _, b in rows)]
    assert relevant == [135, 61, 2, 2]
    distinct = transfer["withdrawal"]["distinct_views"]
    assert (transfer["cohort_size"], transfer["observed"]["reads"], transfer["withdrawal"]["sessions_with_reserve"],
            distinct["masks_with_reserve"], distinct["changes"]) == (71, 514, 3, 12, 8)

    browser = read("demo/browser-check.json")
    js = read("demo/node-check.json")
    assert browser["cases"] == 528 and browser["javascript_errors"] == browser["network_requests"] == 0
    assert [(p["withdrawal_subsets"], p["compact_matches"], p["full_matches"]) for p in js["panels"].values()] == [
        (836, 1672, 1672), (1464, 2928, 2928)]
    html = (ROUND / "demo/search-event-memory.html").read_bytes()
    assert sha256(html).hexdigest() == js["sha256"] == browser["html_sha256"]
    data = json.loads(re.search(rb'<script type="application/json" id="data">(.*?)</script>', html, re.S)[1])
    example = data["cases"]["fresh"]["da61adb7d1dcbd4d/0/0"]
    original = {event[0]: event[1:] for event in example["events"]}
    assert original[39] == [6, [134, 53]] and 2 in original[44][1] and 2 in original[53][1]
    assert 53 in original[44][1] and [original[k][0] for k in [44, 53]] == [10, 20]
    assert sum(map(len, example["compact"])) == 8
    for name in ("Restored search", "Hidden candidate", "Shared evidence"):
        for result in browser["verified_presets"][name]:
            ranks = "[" + ",".join(result.split(" → ")) + "]"
            assert ranks in tex or (name == "Shared evidence" and ranks == "[1,4947,5263]")
    with Image.open(ROUND / "demo/preview.png") as screen, Image.open(HERE / "withdrawal.png") as crop:
        assert screen.size == (1430, 920)
        assert not ImageChops.difference(screen.crop((130, 260, 1300, 631)).convert("RGB"), crop.convert("RGB")).getbbox()

    pdf = pymupdf.open(HERE / "paper.pdf")
    assert len(pdf) == 4 and pdf.metadata["author"] == "Working draft, authorship pending"
    pages, links = [], set()
    if render:
        (HERE / ".preview").mkdir(exist_ok=True)
    for i, page in enumerate(pdf, 1):
        words = page.get_text("words")
        assert list(page.rect) == [0, 0, 612, 792] and len(words) >= 500
        assert all(w[0] >= 43 and w[2] <= 569 and w[1] >= 35 and w[3] <= 735 for w in words)
        assert "\ufffd" not in page.get_text()
        imgs = page.get_images()
        assert len(imgs) == int(i == 2)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False)
        if render:
            pix.save(HERE / ".preview" / f"page-{i}.png")
        links.update(l["uri"] for l in page.get_links() if "uri" in l)
        pages.append({"page": i, "words": len(words), "images": len(imgs),
                      "size_pt": [612, 792], "render_dimensions": [pix.width, pix.height],
                      "render_rgb_sha256": sha256(pix.samples).hexdigest()})
    assert links == set(re.findall(r"\\href\{(https://[^}]+)\}", tex)) and len(links) == 10
    text = " ".join(page.get_text() for page in pdf)
    assert all(k in text for k in ["TABLE I", "TABLE II", "TABLE III", "Fig. 1.", "REFERENCES",
                                   "5,856", "4,600", "1,464", "2,481", "MiMo-V2.5-Pro"])
    assert "??" not in text
    hashes = {f: sha256((HERE / f).read_bytes()).hexdigest() for f in
              ("figure.py", "paper.tex", "paper.pdf", "withdrawal.png", "verify.py")}
    return {"files_sha256": hashes, "source_receipts_sha256": dict(sorted(INPUTS.items())),
            "figure_source_sha256": sha256((ROUND / "demo/preview.png").read_bytes()).hexdigest(),
            "standalone_html_sha256": js["sha256"], "pages": pages, "pdf_links": sorted(links),
            "paper_error_table_rows": len(methods), "paper_edge_table_rows": len(controls),
            "paper_sqlite_table_rows": len(sql_labels), "browser_contract_combinations": 4600,
            "external_search_only": {"backed_withdrawals": relevant[0], "changed": relevant[1],
                                     "actual_next_read_drop": relevant[2], "actual_next_read_refill": relevant[3]}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seal", action="store_true", help="write the checked receipt")
    mode.add_argument("--verify", action="store_true", help="compare with the saved receipt")
    cli.add_argument("--render", action="store_true", help="save local previews in .preview/")
    cli.add_argument("--links", action="store_true", help="check the ten external links with live HTTP HEAD requests")
    args = cli.parse_args()
    result = verify(args.render)
    output = HERE / "verification.json"
    if args.seal:
        output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        assert result == json.loads(output.read_text(encoding="utf-8")), "Manuscript receipt changed"
    if args.links:
        from concurrent.futures import ThreadPoolExecutor
        from urllib.request import Request, urlopen

        def check_link(url):
            req = Request(url, method="HEAD", headers={"User-Agent": "Manuscript-link-verification/1.0"})
            with urlopen(req, timeout=15) as response:
                assert response.status == 200, (url, response.status)
                return response.status

        with ThreadPoolExecutor(max_workers=5) as pool:
            codes = list(pool.map(check_link, result["pdf_links"]))
        print(f"Reached {len(codes)} external resources with HTTP 200.")
    print("Verified four pages, three comparison tables, ten links and exact browser replay.")
