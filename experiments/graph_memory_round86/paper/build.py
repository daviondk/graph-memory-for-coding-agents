"""Cross-check the manuscript, build IEEEtran and inspect every rendered page."""
import argparse
from collections import Counter
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import fitz
import numpy as np
from PIL import Image, ImageOps


HERE = Path(__file__).resolve().parent
R86 = HERE.parent
R85 = R86.parent / "graph_memory_round85"
CROP = (40, 390, 1150, 856)


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def paired(data, groups, seed):
    pool = sorted(set(groups))
    ids = np.array([pool.index(p) for p in groups])
    draws = np.random.default_rng(seed).integers(len(pool), size=(10000,len(pool)))
    rates = np.bincount(ids, weights=data)[draws].sum(1) / np.bincount(ids)[draws].sum(1)
    return [np.mean(data), *np.quantile(rates,[.025,.975])]


def claims():
    demand = read(R86 / "demand/task_metrics.json.gz")
    totals = Counter()
    for row in demand:
        totals.update(row["counts"])
    require((totals["reads"],totals["old_first"] + totals["old_repeat"],totals["old_first"],
             totals["old_first_lower"]) == (4544,1790,776,196), "archived-demand claim")
    x = read(R86 / "external/task_metrics.json.gz")
    rows = list(x.values())
    require((len(rows), len({r["task"] for r in rows}), len({r["project"] for r in rows}),
             sum(r["reads"] for r in rows), sum(r["answers"] for r in rows)) == (99,99,75,1121,2344),
            "holdout units")
    special = {"32":{"HybridLRU":(259,18360),"InternPool":(516,42788),"PlusBoth":(374,23884)},
               "128":{"HybridLRU":(15,2530),"InternPool":(35,4116),"PlusBoth":(61,7595)}}
    for b,plans in special.items():
        for plan, wanted in plans.items():
            body = [r["budgets"][b][plan] for r in rows]
            require(tuple(sum(z.get(key,0) for z in body) for key in ("sql","blob")) == wanted,
                    "measured SQL and BLOB " + b + plan)
    for control, wanted in (("InternPool",[2.50,.36,5.71]),("PlusBoth",[6.15,2.31,11.36])):
        diffs = [(r["budgets"]["128"][control]["exchange"] - r["budgets"]["128"]["HybridLRU"]["exchange"])
                 / r["reads"] for r in rows]
        require(np.allclose(paired(diffs,[r["project"] for r in rows],860431), wanted, atol=.005),
                "equal-task specialized savings")
        if control == "InternPool":
            require(sum(v > 0 for v in diffs) == 6 and sum(v == 0 for v in diffs) == 93, "128 sparse gains")
    d32 = [r["budgets"]["32"]["InternPool"]["exchange"] - r["budgets"]["32"]["HybridLRU"]["exchange"] for r in rows]
    require(tuple(sum(np.sign(d32) == s) for s in (1, -1, 0)) == (55,1,43), "32 directions")
    same = read(R86 / "codec/per_source/transfer_task_metrics.json.gz")
    ablations = {"32":{"PlusFused":(259,35911),"RowBloom":(258,35911),"GlobalBloom16":(330,37972)},
                 "128":{"PlusFused":(15,3855),"RowBloom":(15,3855),"GlobalBloom16":(21,4102)}}
    for b,plans in ablations.items():
        subset = [r for r in same.values() if r["extra"] == int(b)]
        require(len(subset) == len(rows), "ablations identical panel")
        for plan, wanted in plans.items():
            require(tuple(sum(r["methods"][plan].get(field,0) for r in subset) for field in ("sql","blob")) == wanted,
                    "per-source selectivity / format " + b + plan)
        if b == "128":
            require(all(r["counts"].get("only_PlusFused",0)==r["counts"].get("only_RowBloom",0)==0 for r in subset),
                    "matched reads")
    push = list(read(R86 / "pushdown/task_metrics_external.json.gz").values())
    for b, numbers, interval in (("32",(48225,39022,62120,22242),[10.67,5.54,16.37]),
                                 ("128",(4617,2327,5242,2137),[.03,-.41,.45])):
        amounts = []
        for plan in ("HybridLRU","InternPool"):
            for mode in ("global","pushdown"):
                amounts.append(sum(r["costs"][b][plan][mode]["wire"] for r in push))
        require(tuple(amounts) == numbers, "canonical read frames " + b)
        diff = [(r["costs"][b]["HybridLRU"]["pushdown"]["wire"] - r["costs"][b]["InternPool"]["pushdown"]["wire"])
                / r["reads"] for r in push]
        require(np.allclose(paired(diff,[r["project"] for r in push],860711), interval, atol=.005),
                "canonical project intervals")
    clock = read(R86 / "clock_storage/results.json.gz")
    cohort = clock["cohort"]
    require([cohort[k] for k in ("old","added_after","strict_more_sources","accepted_after","strict_answer_occurrences")]
            == [1121,292,438,1413,3024], "event-time availability")
    online = clock["online"]["accepted_after"]
    require([online["totals"]["32/"+plan+"/pushdown"]["wire"] for plan in ("HybridLRU","InternPool")]
            == [53419,32105], "event-time pushed frames")
    c = online["contrasts"]["32/HybridLRU/pushdown - 32/InternPool/pushdown"]
    require(np.allclose([c["mean"],*c["ci95"]], [10.915,6.060,16.098], atol=.0005,rtol=0),
            "event-time task-weighted contrast")
    bloom = read(R86 / "codec/bloom/results.json")
    codecs = read(R86 / "codec/results.json")
    budgets = read(R86 / "budget/results.json")["runs"]
    for panel,cols in (("Spring2",(4,34,6)), ("Spring3",(12,89,28))):
        require((bloom[panel]["totals"]["HybridLRU"]["sql"], codecs[panel]["totals"]["DeflateLRU"]["sql"],
                 bloom[panel]["totals"]["Bloom16"]["sql"]) == cols,"earlier controls")
        require(budgets[panel]["budgets"]["256"]["methods"]["InternPool"].get("sql",0)==0,"budget saturation")
    timing = read(R86 / "timing/results.json")
    require((timing["reps"],timing["opens"],timing["returned"]) == (6,1121,2344),"timing panel")
    for ms,saving,tol in (("0",[10.52,1.71,19.76],.005),("4",[891,632,1172],.5)):
        z=timing["hybrid_minus_intern_us"][ms]
        require(np.allclose([-z["mean"],-z["ci95"][1],-z["ci95"][0]],saving,atol=tol),"shared-server latency")
    require([timing["wire"][m]["all_bytes"] for m in ("HybridLRU","InternPool")] == [76947,62737],
            "TCP control and write accounting")
    link = read(R86 / "link/results.json")
    for wait, observed in (("0",[241.86,74.52,427.93]),("4",[-584.08,-920.32,-264.01])):
        cell=link[wait]
        require(np.allclose([cell["hybrid_minus_intern_us"],*cell["ci95"]], observed, atol=.005),
                "preregistered response under controlled byte and SELECT prices")
        require([cell["totals"][m]["bytes_per_panel"] for m in ("HybridLRU","InternPool")] == [76947,62737],
                "link-study equal serialized transfers")
    t = read(R85 / "hybrid_time/results.json")["Spring2"]["modes"]["session"]["methods"]
    require(np.allclose([t[k]["mean_us"] for k in ("HybridLRU","InternPool","PlusBoth")],
                        [212.07,206.71,90.82],atol=.005),"specialized local time")
    a=read(R85 / "agent/results.json")
    require(set(a["passed"].values()) == {3} and all(v["all"]["n"] == v["all"]["ties"] == 12 for v in a["comparisons"].values()),
            "agent outcomes")
    codecs=read(R86 / "sideinfo/standard/results.json")["Spring4"]["budgets"]["32"]["HybridLRU"]["totals"]
    require([codecs[k] for k in ("old","token","relative_zlib","union")] == [31369,29834,30194,29780],"codec menus")
    sys.path.insert(0, str(R86 / "exhibit"))
    from engine import world
    scenes=read(R86 / "exhibit/scenes.json")
    for case, alternate, paired_cost in (("filter", {"predicate":"Global"}, (131,258)),
                                         ("context", {"codec":"Control"}, (107,122)),
                                         ("eviction", {"method":"InternPool"}, (0,52))):
        config=scenes[case]
        def live(v):
            return world(v["session"],v["step"],v["budget"],v["method"],v["predicate"],v["codec"])
        primary,control=live(config),live(config | alternate)
        require((primary["used"],control["used"]) == paired_cost and primary["answer"]==control["answer"], "live exhibit contrasts")
        if case=="context":
            require(primary["anchors"]==[1,2] and primary["candidate_sizes"]=={"Control":111,"Shared":96,"Standard":96,"Combined":96} and
                    primary["labels"][str(primary["file"])]=="F15" and primary["decoded"]==[0],"observed receiver context")


def render(pdf, preview):
    pages=[]
    with fitz.open(pdf) as doc:
        require(3 <= len(doc) <= 4, "3--4 pages including references")
        for p in doc:
            require(tuple(p.rect) == (0,0,612,792), "Letter size")
            words=p.get_text("words")
            require(len(words) >= 70 and all(p.rect.contains(fitz.Rect(w[:4])) for w in words),"visible typesetting")
            require(all(doc.extract_font(f[0])[3] for f in p.get_fonts()),"embedded fonts")
            pix = p.get_pixmap(matrix=fitz.Matrix(1.2,1.2),alpha=False)
            im = Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
            require(ImageOps.grayscale(im).getextrema()[0] < 48,"nonempty raster")
            pages.append(im)
        content=unicodedata.normalize("NFKC"," ".join(p.get_text() for p in doc))
        for needle in ("1,790","4,544","2,344","2,530","35,911","37,972","39,022","22,242","16.37",
                       "53,419","32,105","3,024","1,413","10.915","6.060","16.098","19.76","1,172","76,947","62,737","31,369","29,780","241.86","427.93","584.08","920.32","OpenAI Codex","REFERENCES"):
            require(needle in content,"missing printed value " + needle)
        require("??" not in content and "\ufffd" not in content,"broken reference or glyph")
        links = [x.get("uri","") for p in doc for x in p.get_links()]
        for key in ("P330.PDF","362686.362692","322234.322238","2611.17440","ed7fa382","graph_memory_round85","graph_memory_round86"):
            require(any(key in uri for uri in links),"reference link " + key)
        require(any(row[2:4] == (CROP[2]-CROP[0],CROP[3]-CROP[1]) for p in doc for row in p.get_images()),"actual demo image")
    if preview:
        sheet = Image.new("RGB",(sum(i.width for i in pages), max(i.height for i in pages)), "white")
        offset=0
        for p in pages:
            sheet.paste(p, (offset,0))
            offset+=p.width
        sheet.save(preview)
    print("Checked recorded results and rendered",len(pages),"IEEE-format pages.")


def build(preview):
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        work=Path(name)
        shutil.copyfile(HERE / "paper.tex", work / "paper.tex")
        with Image.open(R86 / "exhibit/snapshot.webp") as image:
            image.crop(CROP).save(work / "view.png")
        subprocess.run(["tectonic","--only-cached","paper.tex"], cwd=work, check=True,
                       env=dict(os.environ,SOURCE_DATE_EPOCH="1"))
        render(work / "paper.pdf",preview)
        shutil.copyfile(work / "paper.pdf",HERE / "paper.pdf")


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build",action="store_true")
    mode.add_argument("--verify",action="store_true")
    cli.add_argument("--preview",type=Path,help="optional contact sheet from all pages")
    args=cli.parse_args()
    claims()
    if args.build:
        build(args.preview)
    else:
        render(HERE / "paper.pdf",args.preview)
