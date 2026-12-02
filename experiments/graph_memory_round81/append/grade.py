"""Replay each archived read decision and compare the delivered set with a literal full ranking."""
import argparse
from collections import Counter, defaultdict
from math import lcm
from random import Random
from statistics import mean

from predict import HERE, METHODS, archive, fetch, open_archive, save, top, totals, transitions
from study import quantile


def truth(events):
    scale = lcm(*(width for _, (width, paths) in events))
    scores, order = Counter(), {}
    for i, (width, paths) in sorted(events):
        for pos, p in enumerate(paths):
            scores[p] += scale // width
            order[p] = i, -pos
    return sorted(scores, key=lambda p:(scores[p],order[p]), reverse=True)[:3]


def evaluate():
    predictions = fetch(HERE/"predictions.json.gz")
    rows = {}
    for uid,run,task,saved,omitted,headers,observation in transitions():
        pred = predictions[uid]
        expected = truth([*saved,*omitted,observation])
        old = truth([*saved,*omitted])
        assert set(old) == set(truth(saved))
        blob = archive(omitted)
        records = {}
        for m in METHODS:
            forecast = pred["arms"][m]
            correct = set(forecast["tentative"]) == set(expected)
            if forecast["read"]:
                restored = open_archive(blob)
                result = top(totals(sorted([*saved,*restored,observation])))
            else:
                result = forecast["tentative"]
                assert correct
            assert set(result) == set(expected)
            records[m] = dict(read=forecast["read"], side=len(headers[m]), raw=len(blob) if forecast["read"] else 0,
                              tentative_correct=correct)
        assert pred["omitted_bytes"] == len(blob) and not records["Full"]["read"]
        rows[uid] = dict(run=run,task=task,truth=expected,naive=set(pred["naive"])==set(expected),
                         changed=set(expected)!=set(old),raw=len(blob), arms=records)
    assert rows.keys()==predictions.keys()
    return rows


def summary(rows):
    results = {}
    for run in ("3","4"):
        batch = [r for r in rows.values() if r["run"]==run]
        totals_by_arm = {}
        for m in METHODS:
            a = [r["arms"][m] for r in batch]
            totals_by_arm[m] = {k:sum(v[k] for v in a) for k in ("read","raw","side","tentative_correct")}
        by_task = defaultdict(list)
        for r in batch:
            by_task[r["task"]].append(int(r["arms"]["Heavy2"]["read"])-int(r["arms"]["Hash2"]["read"]))
        ds=[mean(v) for _,v in sorted(by_task.items())]
        rng=Random(811433)
        boots=sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
        results[run]=dict(n=len(batch), tasks=len(ds), updates=sum(r["changed"] for r in batch),
                          omitted=sum(r["raw"]>0 for r in batch), naive_errors=sum(not r["naive"] for r in batch),
                          full_reread_bytes=sum(r["raw"] for r in batch), arms=totals_by_arm,
                          delta_read=mean(ds), ci=[quantile(boots,.025),quantile(boots,.975)])
    return results


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    rows=evaluate()
    result=summary(rows)
    save("answers.json.gz",rows,args.verify)
    save("results.json",result,args.verify)
    print(result)
