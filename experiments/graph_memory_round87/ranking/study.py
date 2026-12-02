"""Fit on four Spring runs, replay frozen rankers on July4, July3 and Spring4."""
import argparse
from bisect import bisect_right
from collections import Counter
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np
from model import encode, fit, FLAT, GRAPH


HERE = Path(__file__).resolve().parent
R86 = HERE.parents[1] / "graph_memory_round86"
SOURCE = R86 / "adaptive_read/correction"
ARMS = ("Latest", "Search", "Frequency", "Position", "Flat", "Graph", "Oracle")
TRAIN = {"Spring0", "Spring1", "Spring2", "Spring3"}
TEST = ("July4", "July3", "Spring4")


def json_input(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == ".gz" else data)


def inputs():
    manifest = json_input(R86 / "release_sha256.json")
    files = [SOURCE / "native.json.gz", SOURCE / "task_metrics.json.gz"]
    hashes = {}
    for p in files:
        digest = sha256(p.read_bytes()).hexdigest()
        assert digest == manifest[p.relative_to(R86.parents[1]).as_posix()]
        hashes[p.name] = digest
    return json_input(files[0]), json_input(files[1]), hashes


def forecasts(events):
    searches, opens = events
    clocks = [t for t, _ in searches]
    starts = [s for s, e, f in opens]
    assert clocks == sorted(set(clocks)) and starts == sorted(set(starts))
    assert not set(starts) & set(clocks) and all(s < e for s, e, f in opens)
    rows = []
    for i, (cut, candidates) in enumerate(searches):
        rows.append(candidates)
        confirmed = [f for s, end, f in opens if clocks[0] < s and end < cut]
        addresses, X, freq, pos = encode(rows, confirmed)
        j = bisect_right(starts, cut)
        stop = clocks[i + 1] if i + 1 < len(searches) else float("inf")
        target = opens[j] if j < len(opens) and starts[j] < stop else None
        which = addresses.index(target[2]) if target and target[2] in addresses else -1
        yield cut, target, which, X, freq, pos, len(candidates)


def training(raw, metadata):
    groups = []
    kept = Counter()
    for sid, v in sorted(metadata.items()):
        panel = v["panel"]
        if panel in TRAIN:
            for cut, target, which, X, freq, pos, width in forecasts(raw[sid]):
                kept["searches"] += 1
                if target:
                    kept["targets"] += 1
                if which >= 0:
                    kept["visible"] += 1
                    groups.append((X, which))
    models = {}
    logs = {}
    for name, dim in (("Flat", len(FLAT)), ("Graph", len(FLAT) + len(GRAPH))):
        models[name], logs[name] = fit(groups, dim)
        logs[name]["weights"] = dict(zip((FLAT + GRAPH)[:dim], models[name].tolist()))
    return dict(counts=dict(kept), fits=logs), models


def target_rank(order, index):
    # Report ranks only inside the returned five. Zero denotes a miss.
    matches = [r for r, f in enumerate(order[:5], 1) if f == index]
    return matches[0] if matches else 0


def score(events, meta, models):
    counts = Counter()
    tasks = {a: Counter() for a in ARMS}
    log = []
    for cut, target, which, X, freq, pos, width in forecasts(events):
        counts["forecasts"] += 1
        if not target:
            continue
        counts["targets"] += 1
        counts["visible"] += which >= 0
        counts["pool_above_five"] += len(X) > 5
        counts["excess_candidates"] += max(0, len(X) - 5)
        ranks = dict(Latest=which+1 if 0 <= which < min(5,width) else 0,
                     Search=which+1 if 0 <= which < 5 else 0, Frequency=target_rank(freq, which),
                     Position=target_rank(pos, which), Oracle=int(which >= 0))
        for name, weights in models.items():
            ordered = np.argsort(-(X[:, :len(weights)] @ weights), kind="stable")
            ranks[name] = target_rank(ordered, which)
        for arm, rank in ranks.items():
            tasks[arm]["hit"] += rank > 0
            tasks[arm]["rr60"] += 60 // rank if rank else 0
        counts["wins"] += ranks["Graph"] > 0 and ranks["Flat"] == 0
        counts["losses"] += ranks["Graph"] == 0 and ranks["Flat"] > 0
        log.append([cut, target[0], len(X), *[ranks[a] for a in ARMS]])
    ref = meta["layers"]["native"]
    assert tasks["Search"]["hit"] == ref.get("Search", 0) and tasks["Latest"]["hit"]==ref.get("Latest",0)
    assert counts["targets"] == ref.get("targets", 0) and counts["forecasts"]==ref.get("forecasts",0)
    assert counts["wins"]-counts["losses"] == tasks["Graph"]["hit"]-tasks["Flat"]["hit"]
    return dict(project=meta["project"], task=meta["task"], panel=meta["panel"],
                counts=dict(counts), arms={a:dict(v) for a,v in tasks.items()}), log


def ratio(records, arm, metric):
    denom = 60 if metric == "rr60" else 1
    return np.array([r["arms"][arm].get(metric, 0) / (denom * r["counts"]["targets"]) for r in records])


def summarize(records):
    active = [r for r in records if r["counts"].get("targets", 0)]
    groups = sorted({r["project"] for r in active})
    ids = [groups.index(r["project"]) for r in active]
    draws = np.random.default_rng(870417).integers(len(groups), size=(10000,len(groups)))
    den = np.bincount(ids)[draws].sum(1)
    results = {}
    compared = {}
    for arm in ARMS:
        results[arm] = dict(hit_micro=sum(r["arms"][arm].get("hit",0) for r in active),
                            rr60=sum(r["arms"][arm].get("rr60",0) for r in active),
                            hit_task=float(ratio(active,arm,"hit").mean()),
                            mrr_task=float(ratio(active,arm,"rr60").mean()))
    for a,b in (("Graph","Flat"),("Graph","Search"),("Flat","Search"),("Graph","Position")):
        row = {}
        for k in ("hit","rr60"):
            diff = ratio(active,a,k) - ratio(active,b,k)
            sums = np.bincount(ids, weights=diff)
            bootstrap = sums[draws].sum(1) / den
            row[k] = dict(mean=float(diff.mean()), ci95=np.quantile(bootstrap,[.025,.975]).tolist(),
                          projects_positive=int((sums>1e-12).sum()), projects_negative=int((sums< -1e-12).sum()),
                          projects_tied=int((abs(sums)<=1e-12).sum()))
        compared[a+"-"+b] = row
    counts = Counter()
    for r in records:
        counts.update(r["counts"])
    return dict(sessions=len(records),active_sessions=len(active),projects=len(groups),counts=dict(counts),
                methods=results, contrasts=compared)


def persist(file, obj, verify):
    path = HERE/file
    if verify:
        stored=json_input(path)
        # Allow insignificant BLAS implementation differences in fitted weights,
        # objective/gradient and probabilities. Integer logs and ranks stay exact.
        def compare(a,b):
            if isinstance(a,dict):
                return set(a)==set(b) and all(compare(a[k],b[k]) for k in a)
            if isinstance(a,list):
                return len(a)==len(b) and all(compare(x,y) for x,y in zip(a,b))
            if isinstance(a,float):
                return bool(np.isclose(a,b,rtol=0,atol=1e-7))
            return a==b
        assert compare(stored,obj),file
    else:
        blob=(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
        with path.open("xb") as f:
            f.write(gzip.compress(blob,mtime=0) if path.suffix==".gz" else blob)


def check_splits(meta):
    def values(panels,field):
        return {r[field] for r in meta.values() if r["panel"] in panels}
    assert set(r["panel"] for r in meta.values())==set(TEST)|TRAIN
    for field in ("project","task"):
        train=values(TRAIN,field)
        assert not train & values({"July3","July4"},field)
        assert values({"July3"},field)==values({"July4"},field)
        assert values({"Spring4"},field)==train
    return {p:{f:len(values({p},f)) for f in ("project","task")} for p in sorted(set(TEST)|TRAIN)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("please run without -O")
    raw,meta,hashes=inputs()
    assert set(raw)==set(meta)
    splits=check_splits(meta)
    fit_record,models=training(raw,meta)
    cases={}
    querylog={}
    for sid,v in sorted(meta.items()):
        if v["panel"] in TEST:
            cases[sid],querylog[sid] = score(raw[sid],v,models)
    report = dict(split_counts=splits,inputs=hashes,train=fit_record,
                  evaluations={p:summarize([r for r in cases.values() if r["panel"]==p]) for p in TEST})
    persist("results.json",report,args.verify)
    persist("tasks.json.gz",cases,args.verify)
    persist("queries.json.gz",querylog,args.verify)
    for p,r in report["evaluations"].items():
        print(p, r["counts"]["targets"], {a:x["hit_micro"] for a,x in r["methods"].items()},
              r["contrasts"]["Graph-Flat"]["hit"])


if __name__=="__main__":
    main()
