"""Join sealed node forecasts to observed reads and score prespecified budgets."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256

import numpy as np

from predict import EXP, HERE, R79, load, raw, save, sha

HALF = ("Radius", "Gap", "Hash", "LastHash", "LastRadius")
SEQ = ("SequentialRadius", "SequentialGap")
FULL = ("LeaderAll", "LastAll")
ARMS = HALF + SEQ + FULL


def valid_reads(family, predicted, labels, unique):
    observed = {}
    for r in labels:
        key = tuple(r["node"])
        assert key not in observed
        x = predicted[key]
        assert (r["call"], r["prefix"]) == (x["call"], x["prefix"])
        observed[key] = r["target"]
    if not unique or family != "codestory":
        return observed
    by_id = defaultdict(list)
    for key in observed:
        if predicted[key]["call"]:
            by_id[predicted[key]["call"]].append(key)
    dedup = {}
    for group in by_id.values():
        variants = {(predicted[k]["prefix"], predicted[k]["search_sha"]) for k in group}
        if len(variants) == 1 and predicted[group[0]]["prefix"] is not None:
            assert len({observed[k] for k in group}) == 1
            k = min(group)
            dedup[k] = observed[k]
    return dedup


def rank_decisions(family, uid, forecasts, observed_keys):
    keys = [k for k in observed_keys if forecasts[k]["pool"]]
    digest = lambda k: sha256(raw([family, uid, *k])).hexdigest()

    def value(k, method):
        x = forecasts[k]
        if method == "Hash":
            return 0
        v = x["radius"] if method == "Radius" else x["gap"]
        if v is None:
            return float("inf")
        return v if method == "Radius" else Fraction(*v)

    chosen = {}
    n = (len(keys) + 1) // 2
    boundary = {}
    for mode in ("Radius", "Gap", "Hash"):
        order = sorted(keys, key=lambda k: (-value(k, mode), digest(k)))
        chosen[mode] = order[:n]
        boundary[mode] = int(bool(n and n < len(keys) and value(order[n - 1], mode) == value(order[n], mode)))
    chosen.update(LastHash=chosen["Hash"], LastRadius=chosen["Radius"], LeaderAll=keys, LastAll=keys)
    segments = defaultdict(list)
    for k in keys:
        segments[k[0], forecasts[k]["segment"]].append(k)
    unpaired = 0
    for method in SEQ:
        chosen[method] = []
    for segment in segments.values():
        seq = sorted(segment, key=lambda k: (forecasts[k]["depth"], k))
        assert len({forecasts[k]["depth"] for k in seq}) == len(seq)
        unpaired += len(seq) % 2
        for a,b in zip(seq[::2], seq[1::2]):
            chosen[SEQ[0]].append(a if value(a, "Radius") > 1 else b)
            chosen[SEQ[1]].append(a if value(a, "Gap") > Fraction(1,2) else b)
    assert len({len(chosen[m]) for m in HALF}) == len({len(chosen[m]) for m in SEQ}) == 1
    return chosen, boundary, unpaired


def analyze(unique):
    forecasts = {(r["family"],r["uid"]): {tuple(x["node"]):x for x in r["rows"]}
                 for r in load(HERE / "predictions.json.gz")}
    reads = {(r["family"],r["uid"]):r["reads"] for r in load(R79/"reads.json.gz")}
    assert set(forecasts) == set(reads) and sum(map(len, reads.values())) == 473
    task_rows = []
    for (family, uid), f in sorted(forecasts.items()):
        targets = valid_reads(family, f, reads[family, uid], unique)
        # Selection takes keys only; the true address is used below to judge each answer.
        chosen, boundary, unpaired = rank_decisions(family, uid, f, targets.keys())
        n = len(targets)
        nonempty = [k for k in targets if f[k]["pool"]]
        last_same = sum(f[k]["last"] == f[k]["leader"] for k in nonempty)
        coverage = dict(trajectories=1, with_reads=int(n>0), with_candidates=int(bool(nonempty)),
                        observed=len(reads[family, uid]), included=n, candidates=len(nonempty),
                        no_search=n-len(nonempty), single=sum(len(f[k]["pool"])==1 for k in nonempty),
                        unreachable=sum(f[k]["radius"] is None for k in nonempty),
                        vote_tie=sum(f[k]["gap"] == [0,1] for k in nonempty),
                        in_pool=sum(targets[k] in f[k]["pool"] for k in nonempty), last_equals_leader=last_same,
                        pairs_omitted_singletons=unpaired, radius_boundary_tie=boundary["Radius"],
                        gap_boundary_tie=boundary["Gap"], selected_overlap=len(set(chosen["Radius"]) & set(chosen["Gap"])),
                        sequential_overlap=len(set(chosen[SEQ[0]]) & set(chosen[SEQ[1]])))
        answers = {}
        for arm in ARMS:
            field = "last" if arm.startswith("Last") else "leader"
            answers[arm] = [[*k, int(f[k][field] == targets[k])] for k in chosen[arm]]
        task_rows.append(dict(family=family, uid=uid, coverage=coverage, arms=answers))
    return task_rows


def summary(rows):
    counts = Counter()
    panels = defaultdict(list)
    for r in rows:
        counts.update(r["coverage"])
        panels[r["uid"]].append(r)
    by_arm = {}
    macro = {}
    for arm in ARMS:
        totals = {uid: [hit for r in part for _,_,hit in r["arms"][arm]] for uid,part in sorted(panels.items())}
        totals = {u: h for u,h in totals.items() if h}
        macro[arm] = {u:sum(h)/len(h) for u,h in totals.items()}
        n = sum(map(len,totals.values()))
        hit = sum(map(sum,totals.values()))
        by_arm[arm] = dict(slots=n, hits=hit, micro=hit/n if n else None, tasks=len(totals),
                           task_mean=float(np.mean(list(macro[arm].values()))) if totals else None)
    diffs = {}
    for a,b in (("Radius","Gap"), ("Radius","Hash"), ("Radius","LastRadius"), (SEQ[0],SEQ[1])):
        assert macro[a].keys() == macro[b].keys()
        d = np.array([macro[a][k] - macro[b][k] for k in sorted(macro[a])])
        if len(d):
            rng = np.random.default_rng(800911)
            sampled = rng.choice(d, size=(10000,len(d)), replace=True).mean(axis=1)
            diffs[a+"-"+b] = dict(delta=float(d.mean()), ci=list(np.quantile(sampled,[.025,.975])),
                                   task_plus=int((d>0).sum()), task_minus=int((d<0).sum()), task_equal=int((d==0).sum()))
        else:
            diffs[a+"-"+b] = dict(delta=None, ci=None)
    return dict(coverage=dict(counts), unique_tasks=len(panels), arms=by_arm, contrasts=diffs)


def grade(verify):
    for rel,sign in load(HERE/"seal.json").items():
        assert sha(EXP/rel)==sign
    reports, all_rows = {}, {}
    for mode, unique in (("unique",True), ("all_nodes",False)):
        rows = analyze(unique)
        reports[mode] = {"all":summary(rows)}
        for fam in sorted({r["family"] for r in rows}):
            reports[mode][fam] = summary([r for r in rows if r["family"]==fam])
        all_rows[mode] = rows
    reports["labels_sha256"] = sha(R79/"reads.json.gz")
    save(HERE/"scores.json.gz",all_rows,verify)
    save(HERE/"results.json",reports,verify)
    print(reports["unique"]["all"]["arms"])
    print(reports["unique"]["all"]["contrasts"]["Radius-Gap"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    grade(cli.parse_args().verify)
