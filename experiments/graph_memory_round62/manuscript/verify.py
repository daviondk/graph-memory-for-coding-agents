"""Verify the manuscript against sealed histories, measurements, and the final PDF."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from statistics import median

import fitz

HERE = Path(__file__).resolve().parent
BASE = HERE.parent


def load(part):
    return json.loads((BASE / part).read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    tex = (HERE / "paper.tex").read_text(encoding="utf-8")
    main = {}
    controls = load("strong_controls/results.json")
    for group, filename in (("new", "new-results"), ("confirmation", "confirm-results")):
        main.update(load(f"point_refill/{filename}.json"))
    rows = (("0/0/stateless", controls), ("1024/0/full_map", controls),
            ("1024/8/frontier", main), ("1024/12/frontier", main),
            ("1024/16/frontier", controls), ("1024/32/frontier", controls),
            ("1024/12/all_touched", main), ("1024/12/one_query", main),
            ("1024/12/threats", main), ("1024/8/threats", main))
    panels = ("new", "confirmation")
    printed = {}
    for key, registry in rows:
        counts = []
        for panel in panels:
            value = registry[panel + "/" + key]["total"]
            counts.extend([value["wire"], value["calls"]])
        assert "&" + "&".join(f"{n:,}" for n in counts) + r"\\" in tex
        printed[key] = counts
    areas = {}
    for group in panels:
        base = group + "/1024/12/"
        full, point = [main[base + a] for a in ("frontier", "threats")]
        totals = [v["total"] for v in (full, point)]
        blocks = {project: pairs["wire"] - point["projects"][project]["wire"]
                  for project, pairs in full["projects"].items()}
        assert len(blocks) == 6 and min(blocks.values()) == 0
        assert sum(blocks.values()) == totals[0]["wire"] - totals[1]["wire"]
        areas[group] = dict(project_savings=blocks, sql_bytes=[v["sql_bytes"] for v in totals])
        for number in areas[group]["sql_bytes"]:
            assert f"{number:,}" in tex
        for arm in ("frontier", "threats"):
            assert f"{main[f'{group}/4096/12/{arm}']['total']['wire']:,}" in tex
    assert [v["wire"] for v in (main["new/1024/12/frontier"]["total"], main["new/1024/12/threats"]["total"])] == [10064, 9420]
    assert [sum(n > 0 for n in areas[g]["project_savings"].values()) for g in panels] == [5, 4]
    refinements = load("intervals/confirm-results.json")
    refined = {}
    for arm in ("threats", "interval_only", "birth_only", "both", "placebo"):
        t = refinements["confirmation/1024/8/" + arm]["total"]
        assert f"{t['wire']:,}" in tex
        refined[arm] = {k: t[k] for k in ("targets", "wire", "sql_bytes", "calls")}
    for a in ("both", "threats"):
        for v in refined[a].values():
            assert f"{v:,}" in tex
    sizes = load("intervals/minimality.json")["counts"]
    assert all(f"{sizes[k]:,}" in tex for k in ("interval_orders", "admissible_worlds"))
    server = load("server_index/results.json")
    timing = {}
    for schema in ("posting", "pair"):
        for method in ("frontier", "threats"):
            entries = [server[f"{b}/{schema}/{method}"] for b in range(3)]
            msec = [v["read_ns"]/1e6 for v in entries]
            writes = median(v["write_ns"]/1e6 for v in entries)
            assert " / ".join(f"{v:.2f}" for v in msec) + f" & {writes:.2f}" in tex
            assert len({v["wire"] for v in entries}) == 1
            timing[schema + "/" + method] = dict(read_ms=msec, median_write_ms=writes)
        assert f"{server['0/'+schema+'/frontier']['initial_file_bytes']:,}" in tex
    latency = load("operating_cost/latency-results.json")
    latency_diff = []
    for b in range(3):
        full, narrow = [latency[f"{b}/4/{arm}"] for arm in ("full_map", "threats12")]
        assert full["online_ns"] < narrow["online_ns"]
        assert narrow["calls"] - full["calls"] == 20
        assert full["application_bytes"] - narrow["application_bytes"] == 2811
        latency_diff.append((narrow["online_ns"] - full["online_ns"])/1e6)
    quality = load("quality/results.json")["all"]["pooled"]
    for a in ("graph", "freq32", "anchor8"):
        assert f"{100 * quality['methods'][a]['recall']:.2f}" in tex
    assert quality["n"] == 1489
    returns = load("observed_returns/results.json")["pooled"]
    for a in ("memo", "frontier", "threats"):
        row = returns[f"1024/{a}"]
        assert [row[k] for k in ("queries","wire","opportunities","known_missing","local")] == [33,307,0,13,12]
    demo = load("demo/verification.json")
    assert [demo[k] for k in ("cases","priority_settings","exact_rank_matches","executed_point_rpcs","certified_local")] == [3,99,99,94,5]
    cases = load("demo/cases.json")
    assert [v["query"] for v in cases] == [18,65,37]
    first = cases[0]
    observed_wire = sum(len(bytes.fromhex(first["observed"][k])) for k in ("request", "reply"))
    assert [len(first["changed"]), observed_wire, first["full"]["wire"]] == [8,14,34]
    au = load("point_audit/audit.json")
    for key in ("queries", "local", "calls", "point"):
        assert f"{au['totals'][key]:,}" in tex
    assert au["archive_sha256"] == digest(BASE/"point_refill/new-frames.json.gz")
    server_au = load("server_index/audit.json")["checks"]
    assert server_au["replays"]==72 and server_au["verified_server_exchanges"]==3528
    for folder, seal in (("panel","panel"), ("confirmation","seal")):
        manifest = load(f"{folder}/{seal}.json")
        assert manifest["archive_sha256"] == digest(BASE/folder/"events.json.gz")
    external = set(re.findall(r"\\href\{(https://[^}]+)\}", tex))
    local = set(re.findall(r"\\href\{(\.\./[^}]+)\}", tex))
    with fitz.open(HERE/"paper.pdf") as doc:
        assert len(doc)==4 and doc.metadata["author"]=="Anonymous authors"
        assert all(tuple(page.rect)==(0,0,612,792) for page in doc)
        assert "??" not in "\n".join(page.get_text() for page in doc)
        links = [link for page in doc for link in page.get_links()]
        assert {k["uri"] for k in links if "uri" in k} == external and len(external)==7
        assert {k["file"] for k in links if "file" in k} == local and len(local)==3
        assert all((HERE/k).is_file() for k in local)
        fonts={font[0] for page in doc for font in page.get_fonts()}
        assert all(len(doc.extract_font(i)[3])>0 for i in fonts)
        page_words=[len(page.get_text().split()) for page in doc]
    return dict(table=printed, projects=areas, refinements=refined, server_timing=timing,
                slower_point_milliseconds_at_4ms=latency_diff, pages=len(page_words),
                page_words=page_words, embedded_fonts=len(fonts), references=sorted(external),
                local_links=sorted(local), example_commits=[v["sha"] for v in cases],
                paper_sha256=digest(HERE/"paper.pdf"), source_sha256=digest(HERE/"paper.tex"))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    got=verify()
    target=HERE/"verification.json"
    if args.verify:
        assert got==json.loads(target.read_bytes()), "published receipt differs"
    else:
        target.write_text(json.dumps(got,sort_keys=True,indent=2)+"\n", encoding="utf-8")
    print("Verified four US-letter pages, all fonts, seven references, three local artifacts, and the measured comparisons.")
