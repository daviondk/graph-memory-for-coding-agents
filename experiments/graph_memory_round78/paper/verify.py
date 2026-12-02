"""Reproduce the evidence behind the tables and check the four-page camera-ready layout."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from urllib.request import Request, urlopen

import pymupdf

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
REPO = ROUND.parents[1]
OLD = ROUND.parent / "graph_memory_round77"


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def subsets(original):
    mask = original
    while mask:
        yield mask
        mask = (mask-1) & original
    yield 0


def conflict_counts(tex):
    diagnoses = read(ROUND/"conflicts/diagnoses.json.gz")
    summary = read(ROUND/"conflicts/summary.json")["claude"]
    main = [d for d in diagnoses if d["family"] == "claude"]
    assert len(main) == 3434 and len({d["task"] for d in main}) == 97
    assert sum(2**d["base"].bit_count() for d in main) == 83154
    for budget, expected in (("minimum", (7638,132,0,3895,0)),
                             ("minimum_plus_one",(7359,199,0,4207,0)),
                             ("unlimited",(6186,688,6,5953,8))):
        counts, allowed, wrong = Counter(), 0, 0
        for d in main:
            b = d["budgets"][budget]
            cores, traces = b["cores"], b["traces"]
            counts.update(c.bit_count() for c in cores)
            pairs = [c for c in cores if c.bit_count() <= 2]
            for p in subsets(d["base"]):
                if not any((p & c) == c for c in pairs):
                    allowed += 1
                    wrong += int(all(p & edge for edge in traces))
        observed = (counts[1], counts[2], counts[3], allowed, wrong)
        assert observed == expected
        assert summary[budget]["possible"] == allowed - wrong
        display = f"{counts[1]:,} & {counts[2]:,} & {counts[3]:,} & {wrong} / {allowed:,}"
        assert display in tex
    triples = [d for d in main if any(c.bit_count() == 3 for c in d["budgets"]["unlimited"]["cores"])]
    assert len(triples) == 3 and len({d["task"] for d in triples}) == 3
    assert sum(len(d["budgets"]["unlimited"]["traces"]) for d in main) == 3885
    assert summary["unlimited"]["full_witnesses"] == 122576


def example():
    row = read(ROUND/"conflicts/example.json")
    target = row["target"]
    gold = []
    displayed = {}
    boxes = dict(zip(row["masks"], row["answers"], strict=True))
    for mask in range(1 << len(row["groups"])):
        votes, newest = defaultdict(Fraction), {}
        for j,(den,paths) in enumerate(row["events"]):
            if mask & (1 << j):
                continue
            for pos,f in enumerate(paths):
                votes[f] += Fraction(1,den)
                newest[f] = (j,-pos)
        rank = sorted(votes, key=lambda f:(votes[f],newest[f]), reverse=True)
        if mask == 0:
            assert rank.index(target)+1 == 5
        if rank[1:2] == [target]:
            price = sum(v for j,v in enumerate(row["weights"]) if mask & (1 << j))
            gold.append((price,mask.bit_count(),mask))
    assert len(gold) == 11 and min(gold) == (10,4,57)
    for pin in subsets(57):
        optimum = min((v for v in gold if not v[2]&pin), default=None)
        displayed[pin] = optimum
        assert boxes[pin] == (None if optimum is None else optimum[2])
    assert [None if displayed[p] is None else displayed[p][0] for p in (0,9,17,24,25)] == [10,16,18,18,None]
    assert row["cores"] == [25,41] and row["traces"] == [1,8,48]
    live = read(ROUND/"exhibit/verification.json")
    assert live["rank_two_worlds"] == 11 and live["alternatives"] == [1,8,16]
    assert live["sql_worlds"] == 64 and live["budgeted_selections"] == 48
    assert live["stream"]["answers"] == [None,None,[0,0,0],[4,1,1],[18,2,5],[18,2,5],[10,4,57]]
    assert live["stream"]["worlds"] == 127


def streams(tex):
    prefixes = read(ROUND/"incremental/prefixes.json.gz")
    measurements = read(ROUND/"incremental/ablation/timings.json.gz")
    summary = read(ROUND/"incremental/ablation/summary.json")
    assert len(prefixes) == 122 and sum(len(r["prefixes"]) for r in prefixes.values()) == 501
    ans = Counter()
    for r in prefixes.values():
        for prefix in r["prefixes"]:
            value = prefix["answer"]
            ans["unreachable" if value is None else ("initial" if value[2] == 0 else "changed")] += 1
    assert ans == {"unreachable":413,"initial":36,"changed":52}
    worlds = sum(1 << (p["h"]-1) for r in prefixes.values() for p in r["prefixes"])
    assert worlds == 17480
    by = defaultdict(list)
    for rep,uid,mode,order,*times in measurements["raw"]:
        assert len(set(order))==4 and set(order) == set("CBRI") and 0 <= rep < 8
        for key,val in zip(order,times,strict=True):
            by[uid,mode,key].append(val)
    panels = {}
    for family,label in (("Claude","Claude Code"),("moatless","Moatless"),("codestory","CodeStory")):
        units = [k for k,r in prefixes.items() if r["family"] == family]
        nquery = sum(len(prefixes[k]["prefixes"]) for k in units)
        stats = summary["families"][family]
        outcomes = {}
        for mode in ("each","last"):
            arms = {}
            for key in ("B","I"):
                per_task = []
                for k in units:
                    vals = by[k,mode,key]
                    assert len(vals)==8 and all(v > 0 for v in vals)
                    n = len(prefixes[k]["prefixes"]) if mode=="each" else 1
                    per_task.append(median(vals)/1000/n)
                arms[key] = per_task
            p95 = {k:sorted(v)[ceil(.95*len(v))-1] for k,v in arms.items()}
            assert p95 == {k:stats[mode]["timing_us"][k]["p95"] for k in arms}
            if mode == "each":
                assert all(i<b for i,b in zip(arms["I"],arms["B"],strict=True))
                cell = f"{label} & {len(units)} & {nquery} & {p95['B']:.2f} & {p95['I']:.2f}"
                assert cell in tex
                ci = stats[mode]["I_minus"]["B"]["mean_delta_ci"]
                assert f"[{-ci[1]:.2f}, {-ci[0]:.2f}]" in tex
            outcomes[mode] = p95
        panels[family] = outcomes
    ext = read(OLD/"external_solver/summary.json")
    assert ext["n"]==224 and ext["audits"]["unsat"]==189
    timings=ext["panels"]["Claude"]["all"]["time"]
    for k in ("S","Z"):
        assert f"{timings[k]['p95_us']/1000:.3f}" in tex
    return panels


def observed_reads(tex):
    directory = ROUND / "incremental/observed"
    projection = read(directory / "projection.json.gz")
    measurements = read(directory / "timings.json.gz")
    summary = read(directory / "summary.json")
    units = defaultdict(list)
    reads = missing = empty = 0
    for branch in projection:
        units[branch["family"]].append(branch["uid"])
        visible = set()
        branch_reads = 0
        for action, target in branch["ops"]:
            if action == "w":
                visible.update(target)
            else:
                assert action == "r"
                branch_reads += 1
                missing += target not in visible
        reads += branch_reads
        empty += branch_reads == 0
    assert (len(projection), reads, missing, empty) == (68, 343, 162, 7)
    by_unit = defaultdict(list)
    for rep, family, uid, order, *times in measurements["raw"]:
        assert 0 <= rep < 6 and set(order) == set("BDE")
        for arm, elapsed in zip(order, times, strict=True):
            by_unit[family, uid, arm].append(elapsed)
    means = {}
    for family, n in {"moatless": 26, "independent": 14, "codestory": 28}.items():
        ids = units[family]
        assert len(set(ids)) == len(ids) == n
        deltas = []
        for uid in ids:
            deferred, eager = (by_unit[family, uid, arm] for arm in "DE")
            assert len(deferred) == len(eager) == 6
            deltas.append((median(deferred) - median(eager)) / 1000)
        effect = summary["families"][family]["D_minus"]["E"]
        avg = sum(deltas) / n
        assert abs(avg - effect["mean_delta"]) < 1e-10
        means[family] = round(avg, 2)
        lo, hi = effect["mean_delta_ci"]
        if family == "codestory":
            assert lo < 0 < hi
        else:
            assert hi < 0 and f"${-avg:.2f}$" in tex
    for text in ("replay of 68 archived branches", "343 actual file reads", "162 reads", "Seven branches had no reads",
                 "microseconds per complete stream", "26 Moatless", "14 tasks", "28 CodeStory"):
        assert text in tex
    return dict(branches=len(projection), reads=reads, missing=missing, no_reads=empty, mean_deferred_minus_eager_us=means)


def verify_link(url):
    headers = {"Range":"bytes=0-2047", "User-Agent":"Mozilla/5.0 (compatible; research artifact link verification)"}
    with urlopen(Request(url, headers=headers),timeout=15) as result:
        assert result.status in (200,206) and result.read(8)
        return result.status


def layout(tex, render, online):
    urls = set(re.findall(r"\\href\{(https://[^}]+)\}",tex))
    for url in urls:
        if "/daviondk/graph-memory-for-coding-agents/" in url:
            m=re.search(r"/(tree|blob)/([0-9a-f]{40})/(.*)",url)
            assert m, url
            probe = subprocess.check_output(["git","cat-file","-t",m[2]+":"+m[3]],cwd=REPO,text=True)
            assert probe.strip()==m[1], url
    if online:
        with ThreadPoolExecutor(max_workers=5) as pool:
            for url,code in zip(sorted(urls),pool.map(verify_link,sorted(urls)),strict=True):
                print(code,url)
    if render:
        out=HERE/".preview"
        out.mkdir(exist_ok=True)
        subprocess.run(["pdftoppm","-r","110","-png",str(HERE/"paper.pdf"),str(out/"page")],check=True)
    links, full, pages = set(), [], []
    with pymupdf.open(HERE/"paper.pdf") as doc:
        assert len(doc)==4 and doc.metadata["author"]=="Working draft, authorship pending"
        for page in doc:
            assert list(page.rect)==[0,0,612,792]
            assert all(f[1] != "n/a" for f in page.get_fonts(full=True)), "Unembedded font"
            words=page.get_text("words")
            assert 330<len(words)<1200
            assert all(45<w[0] and w[2]<567 and 30<w[1] and w[3]<733 for w in words)
            full.append(page.get_text())
            links.update(x["uri"] for x in page.get_links() if x.get("uri"))
            pages.append(dict(words=len(words),lowest=round(max(w[3] for w in words),1),
                        render_sha256=sha256(page.get_pixmap(alpha=False).samples).hexdigest()))
    assert urls==links
    for needle in ("83,154","5,953","5,945","17,480","53.77","41.54","50.38","37.74","32.35","24.61",
                   "343 actual","162 reads","2.39","4.26","13,716","16,372","5.254","/diagnose","/stream","Reiter","PRINCE","FaDE","OpenAI Codex"):
        assert needle in "\n".join(full), needle
    assert "REFERENCES" in full[-1]
    log = HERE/"paper.log"
    if log.exists():
        body=log.read_text("utf-8",errors="replace")
        assert "Overfull" not in body and "undefined references" not in body and "undefined citations" not in body
    return sorted(links),pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true",help="Compare generated receipt with the published one")
    parser.add_argument("--render",action="store_true")
    parser.add_argument("--online",action="store_true",help="Also resolve every remote URI over HTTP")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run with Python assertions enabled")
    for p in (ROUND/"conflicts/study.py",ROUND/"incremental/study.py",ROUND/"incremental/ablation/check.py",
              ROUND/"exhibit/verify.py"):
        subprocess.run([sys.executable,"-B","-X","utf8",str(p),"--verify"],cwd=p.parent,check=True,stdout=subprocess.DEVNULL)
    tex=(HERE/"paper.tex").read_text("utf-8")
    conflict_counts(tex)
    example()
    panels=streams(tex)
    observed=observed_reads(tex)
    links,pages=layout(tex,args.render,args.online)
    named=(HERE/"paper.tex",HERE/"paper.pdf",HERE/"conflict.png",HERE/"stream.pdf",ROUND/"conflicts/summary.json",
           ROUND/"conflicts/example.json",ROUND/"conflicts/diagnoses.json.gz",ROUND/"exhibit/verification.json",
           ROUND/"incremental/prefixes.json.gz",ROUND/"incremental/ablation/summary.json",ROUND/"incremental/ablation/timings.json.gz",
           ROUND/"incremental/observed/projection.json.gz",ROUND/"incremental/observed/timings.json.gz",
           ROUND/"incremental/observed/summary.json")
    result=dict(pages=pages,links=links,panel_p95_us=panels,observed_file_reads=observed,
                files={p.relative_to(ROUND).as_posix():digest(p) for p in named})
    raw=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"verification.json"
    if args.verify:
        assert raw==file.read_bytes()
    else:
        file.write_bytes(raw)
    print(f"Verified {len(pages)} pages, {len(links)} destinations, 83,154 protection choices, 501 constructed prefix queries and 343 observed file reads.")


if __name__=="__main__":
    main()
