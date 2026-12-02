"""Paired held-out evaluation of the same three memory slots with and without tool type."""
from collections import Counter, defaultdict
from hashlib import sha256
from random import Random
from model import HERE, NAMES, read, save
import sys


def contrast(rows, a, b):
    if not rows:
        return None
    by = defaultdict(lambda: [0,0])
    diffs = []
    for row in rows:
        ar, br = row["ranks"][a], row["ranks"][b]
        d = int(0 < ar <= 3) - int(0 < br <= 3)
        by[row["task"]][0] += 1
        by[row["task"]][1] += d
        diffs.append(d)
    blocks = [tuple(by[k]) for k in sorted(by)]
    rng = Random(72039)
    samples = []
    for _ in range(10000):
        sample = rng.choices(blocks, k=len(blocks))
        samples.append(sum(d for n,d in sample)/sum(n for n,d in sample))
    samples.sort()
    def quantile(p):
        t = (len(samples)-1)*p
        i = int(t)
        return samples[i] + (samples[i+1]-samples[i])*(t-i)
    return dict(wins=diffs.count(1), losses=diffs.count(-1), ties=diffs.count(0),
                delta=sum(diffs)/len(diffs), ci=[quantile(.025),quantile(.975)], tasks=len(blocks))


def stats(rows):
    if not rows:
        return dict(n=0)
    metrics = {}
    for method in rows[0]["ranks"]:
        ranks = [r["ranks"][method] for r in rows]
        metrics[method] = dict(hit1=ranks.count(1), hit2=sum(0 < v <= 2 for v in ranks),
                               hit3=sum(v > 0 for v in ranks), mrr3=sum(1/v for v in ranks if v)/len(rows))
    return dict(n=len(rows), tasks=len({r["task"] for r in rows}), coverage=sum(r["covered"] for r in rows),
                changed=sum(r["changed"] for r in rows), metrics=metrics, primary=contrast(rows, "typed", "all"))


def run():
    marks = read(HERE / "seal.json")
    assert all(sha256((HERE/k).read_bytes()).hexdigest() == v for k,v in marks.items())
    truth, predictions = (read(HERE/p) for p in ("closed-labels.json.gz", "predictions.json.gz"))
    roster = {r["id"]:r for r in read(HERE / "roster.json.gz")}
    cases = []
    for sid, preds in predictions.items():
        labels = truth[sid]
        for rec in preds:
            pair = labels.get(str(rec["node"]))
            if not pair:
                continue
            typ, p = pair
            orders = dict(rec["predictions"])
            orders["typed"] = orders[typ]
            orders["swapped"] = orders["edit" if typ=="read" else "read"]
            ranks = {k:v.index(p)+1 if p in v else 0 for k,v in orders.items()}
            cases.append(dict(task=sid, node=rec["node"], release=roster[sid]["release"], repo=roster[sid]["repo"],
                              kind=typ, covered=p in rec["candidates"], changed=orders["typed"]!=orders["all"], ranks=ranks))
    report = {"all":stats(cases), "by_kind":{}, "by_release":{}, "by_repo":{}}
    for key in ("kind","release","repo"):
        for val in sorted({r[key] for r in cases}):
            report["by_"+key][val] = stats([r for r in cases if r[key]==val])
    report["single_contrasts"] = {m:contrast(cases,"typed",m) for m in (*NAMES,"mixed","swapped")}
    report["selected"] = len(roster)
    report["total_nodes_predicted"] = sum(map(len,predictions.values()))
    report["tasks_without_evaluable_action"] = sorted(set(roster)-{r["task"] for r in cases})
    return report, cases


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    res, detail = run()
    save(HERE / "results.json", res, verify)
    save(HERE / "per-action.json.gz", detail, verify)
    print(res["all"])
    for k,v in res["by_kind"].items():
        print(k, v["n"], v["primary"], {n:m["hit3"] for n,m in v["metrics"].items()})
