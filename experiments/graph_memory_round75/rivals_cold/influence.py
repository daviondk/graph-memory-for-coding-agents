"""Descriptive leave-one-task-out sensitivity of the archived across-query p95 comparison."""
import gzip
import json
from pathlib import Path
from statistics import median
import sys

HERE=Path(__file__).resolve().parent


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def percentile95(values):
    ordered=sorted(values)
    i,remainder=divmod(95*(len(values)-1),100)
    return ordered[i]+(ordered[min(i+1,len(ordered)-1)]-ordered[i])*remainder/100


def measure():
    roster={r["sha"]:r["task"] for r in read(HERE.parent/"cold/roster.json.gz")}
    runs=read(HERE/"times.json.gz")["times"]
    groups={}
    for rep,key,method,elapsed in runs:
        groups.setdefault((key,method),[]).append(elapsed/1000)
    tasks=sorted(set(roster.values()))
    assert len(tasks)==36 and len(roster)==76 and all(len(times)==6 for times in groups.values())
    result={}
    for omitted in [None,*tasks]:
        keys=[key for key,task in roster.items() if task!=omitted]
        rates={m:percentile95([median(groups[key,m]) for key in keys]) for m in ("directed","min_pair","cardinality")}
        result[omitted or "all"]={"n":len(keys),"p95_us":rates,"pair_minus_leaders_us":rates["min_pair"]-rates["directed"]}
    differences=[result[t]["pair_minus_leaders_us"] for t in tasks]
    return {"by_omitted_task":result,"leave_one_out_delta_range_us":[min(differences),max(differences)],
            "lower_when_task_removed":sum(d<0 for d in differences),"tasks":len(tasks),
            "all_delta_us":result["all"]["pair_minus_leaders_us"]}


if __name__=="__main__":
    result=measure()
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"influence.json"
    if "--verify" in sys.argv:assert file.read_bytes()==data
    else:file.write_bytes(data)
    print({k:v for k,v in result.items() if k!="by_omitted_task"})
