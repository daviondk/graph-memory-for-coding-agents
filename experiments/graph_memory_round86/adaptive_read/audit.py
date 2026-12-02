"""Audit serialized forecasts against native receipt times and independently score next Reads."""
from collections import Counter
import math
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
# This entry point shares its name with the older R83 historical predictor.
import importlib.util
spec=importlib.util.spec_from_file_location("r86nextfile",HERE/"predict.py")
method=importlib.util.module_from_spec(spec)
sys.path.pop(0)
spec.loader.exec_module(method)


def main():
    clocks=method.confirm.read(HERE/"receipts.json.gz")
    forecasts=method.confirm.read(HERE/"predictions.json.gz")
    rows=method.confirm.read(HERE/"task_metrics.json.gz")
    results=method.confirm.read(HERE/"results.json")
    assert set(forecasts["sessions"])==set(rows)==set(clocks)
    arms=forecasts["methods"]
    total=Counter()
    for panel,sid,task,project,records in method.inputs():
        visible=[]
        due=[]
        truth=Counter()
        hits={m:Counter() for m in arms}
        all_rows=[]
        for i,((words,calls),(cut,attempts),snapshot) in enumerate(zip(records,clocks[sid],forecasts["sessions"][sid])):
            t,updates,numseen,w,advice,target,a,s=snapshot
            assert t==cut and updates==sum(1 for val in due if val is not None and val<cut)
            complete=sorted((start,f) for start,end,f in visible if end<cut)
            assert numseen==len(complete)
            all_rows.append([f+1 for f in words])
            pool={f for row in all_rows[-8:] for f in row}|{f for _,f in complete[-8:]}
            assert len(advice)==len(arms) and all(set(rank)<=pool for m,rank in zip(arms,advice) if m!="Search")
            assert all(len(set(rank))==len(rank)<=5 for rank in advice)
            assert all(0<v<1 for v in w) and math.isclose(sum(w),1)
            if updates==0:
                assert w==[.5,.25,.25] and advice[arms.index("Static")]==advice[arms.index("Adaptive")]
            expected=(calls[0][1]+1) if calls else None
            assert target==expected
            truth["forecasts"]+=1
            if target is not None:
                truth["target"]+=1
                within=target in pool
                assert (a is not None)==(s is not None)==within
                truth["ceiling"]+=within
                for m,rank in zip(arms,advice):
                    idx=rank.index(target)+1 if target in rank else 0
                    hits[m]["hit1"]+=idx==1
                    hits[m]["hit5"]+=idx>0
                    hits[m]["rr5"]+=1/idx if idx else 0
                if within:
                    hits["Adaptive"]["nll"]+=-math.log(a)
                    hits["Static"]["nll"]+=-math.log(s)
                    ends=[end for start,end,ok in attempts if start<=calls[0][0]]
                    due.append(max(ends) if None not in ends else None)
            assert [step for step,end,ok in attempts if ok]==[step for step,_ in calls]
            valid={start:end for start,end,ok in attempts if ok}
            visible.extend((st,valid[st],f+1) for st,f in calls)
        ref=rows[sid]
        assert ref["panel"]==panel and ref["task"]==task and ref["project"]==project
        assert all(v==ref["counts"].get(k,0) for k,v in truth.items())
        for m in arms:
            assert all(math.isclose(v,ref["methods"][m].get(k,0),abs_tol=1e-12) for k,v in hits[m].items())
        total.update(truth)
    for p,r in results.items():
        if isinstance(r,dict):
            assert sum(row["counts"].get("target",0) for row in rows.values() if row["panel"]==p)==r["counts"]["target"]
    print("Independently checked",len(rows),"sessions,",total["forecasts"],"forecast cutoffs and",total["target"],"first-read labels.")


if __name__=="__main__":
    main()
