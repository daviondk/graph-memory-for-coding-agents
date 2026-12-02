"""Distinguish future starts from pending completions in retrospective search intervals."""
import argparse
from collections import Counter
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("r86nextfile",HERE/"predict.py")
method=importlib.util.module_from_spec(spec)
spec.loader.exec_module(method)


def report():
    clock=method.confirm.read(HERE/"receipts.json.gz")
    ledger=method.confirm.read(HERE/"task_metrics.json.gz")
    panels={}
    for panel,sid,task,project,records in method.inputs():
        before=method.confirm.evaluate(records)
        scores=ledger[sid]
        counts=Counter()
        previous=[]
        affected=set()
        actual_targets=set()
        for (cut,calls),(_,matches) in zip(clock[sid],records):
            hidden=[(s,e) for s,e in previous if e>=cut]
            counts["affected_forecasts"]+=bool(hidden)
            counts["affected_forecasts_with_target"]+=bool(hidden and matches)
            counts["issued_pending"]+=sum(s<cut for s,e in hidden)
            counts["unissued"]+=sum(s>=cut for s,e in hidden)
            affected.update(s for s,e in hidden)
            actual_targets.update(s for s,e in hidden if matches)
            previous.extend((s,e) for s,e,ok in calls if ok)
        counts["unique_hidden_reads"]=len(affected)
        counts["unique_hidden_at_scored_forecasts"]=len(actual_targets)
        counts["sessions_affected"]=bool(affected)
        assert counts["issued_pending"]+counts["unissued"]==scores["counts"].get("blocked_prior_reads",0)
        for name in ("Search","Blend8","FreshGate5","Window2_5"):
            counts["old_hits_"+name]=before.get(name,0)
            counts["strict_hits_"+name]=scores["methods"][name].get("hit5",0)
        panels.setdefault(panel,Counter()).update(counts)
    return {p:dict(v) for p,v in panels.items()}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    require=method.confirm.require
    require(__debug__,"run without -O")
    data=report()
    method.save("visibility.json",data,not args.collect)
    for p,r in sorted(data.items()):
        print(p,{k:r[k] for k in ("issued_pending","unissued","affected_forecasts","sessions_affected",
                                  "unique_hidden_reads","old_hits_Blend8","strict_hits_Blend8")})
