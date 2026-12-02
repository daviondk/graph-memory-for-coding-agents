"""Verify answers from the sealed chronological decisions and count exact fetch/metadata bytes."""
import argparse
from collections import defaultdict
from random import Random
from statistics import mean

from predict_clock import HERE
from predict import archive, fetch, open_archive, save, transitions
from grade import truth
from study import quantile


def evaluate():
    preds=fetch(HERE/"predictions.json.gz")
    previous=fetch(HERE.parent/"answers.json.gz")
    rows={}
    for uid,run,task,saved,omitted,headers,observation in transitions():
        p=preds[uid]
        expected=truth([*saved,*omitted,observation])
        old=previous[uid]
        assert expected==old["truth"] and p["header"]==old["arms"]["Scalar"]["side"]
        blob=archive(omitted)
        stats={}
        for arm,extra in (("clock",0),("stamped",p["extra"])):
            remote=p[arm+"_fetch"]
            final=truth([*saved,*open_archive(blob),observation]) if remote else p["tentative"]
            assert set(final)==set(expected)
            stats[arm]=dict(read=remote,side=p["header"]+extra,raw=len(blob) if remote else 0)
        rows[uid]=dict(task=task,run=run,residual=bool(omitted),**stats,scalar=old["arms"]["Scalar"])
    return rows


def summary(rows):
    results={}
    for run in ("3","4"):
        batch=[r for r in rows.values() if r["run"]==run]
        blocks=defaultdict(list)
        for r in batch:
            blocks[r["task"]].append(int(r["clock"]["read"])-int(r["scalar"]["read"]))
        ds=[mean(v) for _,v in sorted(blocks.items())]
        rng=Random(811511)
        boot=sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
        by={a:{key:sum(r[a][key] for r in batch) for key in ("read","raw","side")}
            for a in ("clock","stamped","scalar")}
        results[run]=dict(n=len(batch),tasks=len(blocks),nonempty=sum(r["residual"] for r in batch),
                          delta=mean(ds),ci=[quantile(boot,.025),quantile(boot,.975)],arms=by,
                          saved_tasks=sum(x<0 for x in ds))
    return results


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    rows=evaluate()
    result=summary(rows)
    save("clock/answers.json.gz",rows,args.verify)
    save("clock/results.json",result,args.verify)
    print(result)
