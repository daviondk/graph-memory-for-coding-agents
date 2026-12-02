"""Score immutable complete agent answers with task-level paired uncertainty."""
import argparse
from collections import Counter, defaultdict
from statistics import mean
import numpy as np
from sets import ROOT, TYPES, author_functions, get, previous

ARMS = ("original", "outcome_edge", "proposal_edge", "outcome_frequency", "proposal_frequency")
GOLD_SHA = previous.load(previous.OLD/"label_manifest.json")["release_file_sha256"]


def project_gold():
    release = get("data/benchmark.json", GOLD_SHA).json()
    calendar, _ = previous.histories()
    chosen = {}
    for task, info in calendar.items():
        row = release[info["repo"].split("/")[-1]][task]
        assert row["base_commit"] == info["base"]
        chosen[task] = {k: sorted(set(row[k] or [])) for k in TYPES}
    previous.save(ROOT/"gold.json.gz", chosen, False)


def metrics(tp, num, gold):
    return dict(TP=tp, FP=num-tp, FN=gold-tp, P=tp/num if num else 0,
                R=tp/gold if gold else 0, F1=2*tp/(num+gold) if num+gold else 0)


def evaluate(verify, upstream=False):
    for rel, sig in previous.load(ROOT/"seal.json").items():
        assert previous.sha256((previous.EXP/rel).read_bytes()).hexdigest() == sig
    labels = previous.load(ROOT/"gold.json.gz")
    previous_gold = {r["id"]: sorted(r["gold"]) for r in previous.load(previous.OLD/"labels.jsonl.gz")}
    assert {t:v["PR_EXIST"] for t,v in labels.items()} == previous_gold
    source_rows = previous.load(ROOT/"inputs.json.gz")
    calendar, _ = previous.histories()
    original_metadata = Counter()
    for r in source_rows:
        if r["run_commit"] != calendar[r["id"]]["base"]:
            original_metadata[r["method"]] += 1
    micro = author_functions()["micro"] if upstream else None
    groups = defaultdict(lambda: defaultdict(dict))
    for row in previous.load(ROOT/"predictions.json.gz"):
        id_, kind = row["id"], row["kind"]
        origin = set(row["original"])
        if not labels[id_][kind]:
            continue
        preds = {"original": origin}
        for writer, arms in row["policies"].items():
            for key, record in arms.items():
                pair = record["swap"]
                new = origin
                if pair:
                    a, b = pair
                    assert a in origin and b not in origin
                    assert record["probes"][-1] == [b,200]
                    new = (origin - {a}) | {b}
                assert len(new) == len(origin)
                preds[writer+"_"+key] = new
        groups[kind,row["method"]][row["run"]][id_] = preds
    results = {}
    rows = []
    checked = 0
    for (kind, method), runs in groups.items():
        ids = sorted(next(iter(runs.values())))
        gold = {i:set(labels[i][kind]) for i in ids}
        repos = [calendar[t]["repo"] for t in ids]
        strata = [[i for i,k in enumerate(repos) if k == g] for g in sorted(set(repos))]
        rng = np.random.default_rng(79118)
        draws = np.concatenate([rng.choice(s, size=(10000,len(s)), replace=True) for s in strata], axis=1)
        cells = {}
        for arm in ARMS:
            mr = []
            hit = []
            total = []
            switches = 0
            for run, cases in sorted(runs.items()):
                assert sorted(cases) == ids
                target = {i:cases[i][arm] for i in ids}
                found = [len(gold[i] & target[i]) for i in ids]
                size = [len(target[i]) for i in ids]
                ng = [len(gold[i]) for i in ids]
                for i, t, n, g in zip(ids,found,size,ng):
                    rows.append([kind,method,run,i,arm,t,n,g])
                hit.append(found)
                total.append(np.array(size) + ng)
                switches += sum(target[i] != cases[i]["original"] for i in ids)
                m = metrics(sum(found),sum(size),sum(ng))
                if micro:
                    ref = micro(target,gold)
                    assert all(abs(ref[k]-v) < 1e-12 for k,v in m.items())
                    checked += 1
                mr.append(m)
            h, d = np.array(hit), np.array(total)
            if arm == "original":
                base_hits = h.copy()
            diff = h - base_hits
            rep_delta = (2*diff[:,draws].sum(axis=2) / d[:,draws].sum(axis=2)).mean(axis=0)
            sums = diff.sum(axis=0)
            cells[arm] = dict(by_run=mr, delta=(2*diff.sum(axis=1)/d.sum(axis=1)).mean(),
                              ci=list(np.quantile(rep_delta,[.025,.975])), changes=switches,
                              gains=int((diff>0).sum()),losses=int((diff<0).sum()),
                              task_plus=int((sums>0).sum()),task_minus=int((sums<0).sum()),
                              mean={k:mean(r[k] for r in mr) for k in ("F1","P","R")},
                              sums={k:sum(r[k] for r in mr) for k in ("TP","FP","FN")})
        results.setdefault(kind,{})[method] = dict(tasks=len(ids),runs=len(runs),arms=cells)
    meta = dict(source_commit_mismatch_run_issues=dict(original_metadata),
                eligible={k:sum(bool(v[k]) for v in labels.values()) for k in TYPES},systems=results)
    previous.save(ROOT/"results.json.gz",meta,verify)
    previous.save(ROOT/"scores.json.gz",rows,verify)
    if micro:
        print("Author scoring cells",checked)
    for k in TYPES:
        for m,c in sorted(results[k].items()):
            a,b=c["arms"]["original"],c["arms"]["outcome_edge"]
            print(k,m,c["runs"], round(a["mean"]["F1"],4),round(b["mean"]["F1"],4),b["ci"],b["gains"],b["losses"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true")
    args = cli.parse_args()
    if not args.verify:
        project_gold()
    evaluate(args.verify,args.upstream)
