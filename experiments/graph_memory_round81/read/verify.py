"""Verify the frozen online study, including overlapping reads and independent hit totals."""
from fractions import Fraction
from statistics import mean

from grade import evaluate
from predict import HERE, METHODS, SOURCES, forecast, load, replay


def fixture():
    # Read 4 starts under head 1 but finishes after a search has replaced it with head 3.
    # Read 10 restores head 1. Its future receipt must not overwrite the earlier correction yet.
    x = dict(search=[[0,1,"list",[1,2]], [5,6,"list",[3,2]], [8,9,"list",[1,2]]],
             reads=[[4,7,True,2], [6,None,False,None], [7,8,True,3], [10,12,True,1], [11,14,True,2], [13,15,True,1]])
    out = replay(x)
    assert out[4]["rank"]["Correction"][0] == 1
    assert out[6]["rank"]["Last"][0] == 1
    assert out[10]["rank"]["Correction"][0] == 2 and out[11]["rank"]["Correction"][0] == 2
    assert out[13]["rank"]["Correction"][0] == 1


def verify():
    fixture()
    forecast(True)
    evaluate(True)
    pred, metric = load(HERE/"predictions.json.gz"),load(HERE/"task-metrics.json.gz")
    report=load(HERE/"results.json")
    for run, d in SOURCES.items():
        episodes = load(d/"episodes.json.gz")
        for m in METHODS:
            for k in (1,3):
                by_task = {}
                for sid, v in episodes.items():
                    hits = by_task.setdefault(v["task"], [])
                    for start,end,ok,target in v["reads"]:
                        if end is not None and ok and target is not None:
                            hits.append(target in pred[run][sid]["calls"][str(start)]["rank"][m][:k])
                for t, hits in by_task.items():
                    rec=metric[run][t]["methods"][m]
                    assert rec["hit"+str(k)]==sum(hits) and rec["n"]==len(hits)
                expected=report[run]["panels"]["all"][str(k)]["methods"][m]
                assert sum(sum(x) for x in by_task.values())==expected["hits"]
                macro=mean(Fraction(sum(x),len(x)) for x in by_task.values() if x)
                assert abs(float(macro)-expected["task_mean"])<1e-12
    print("Overlapping-call fixture and all native per-task and aggregate hit counts verified.")


if __name__=="__main__":
    verify()
