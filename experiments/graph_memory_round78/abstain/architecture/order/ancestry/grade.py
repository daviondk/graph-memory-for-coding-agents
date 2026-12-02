"""Replay ancestry-constrained reads; publish partial-identification bounds before any refinements."""
import argparse
from itertools import product
from math import isclose
from pathlib import Path
from statistics import mean
import json
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[1]))
from grade import PRIMARY, load_data, resample, summary
from forecast import read_json, verified_rows

ALL=(*PRIMARY,"locagent")


def score(verify,refined):
    history=read_json(ROOT.parent/"results.json")["calendar"]["time"]
    initial=verified_rows(ROOT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    if refined:
        replacements=read_json(ROOT/"refined.json")["bounds"]
        assert len(replacements)==len(initial)
        for r,rep in zip(initial,replacements):
            assert [r["repo"],r["method"],r["run"],r["id"]]==rep[:4]
            for k,val in zip(("edge","pop"),rep[4:]):
                low,high=r["bounds"][k]
                assert low<=val<=high
                r["bounds"][k]=[val,val]
    times=verified_rows(ROOT.parent,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    clock={(r["method"],r["run"],r["id"]):r["time"] for r in times}
    q={(r["method"],r["run"],r["id"]):r["bounds"] for r in initial}
    all_rows,_,_=load_data()
    allowed=[r for r in all_rows if r["order"]=="forward"]
    out={}
    selected=[]
    for m in ALL:
        part=[r.copy() for r in allowed if r["method"]==m]
        variable=[]
        changes={k:{"certain_lost":0,"possible_lost":0} for k in ("edge","pop")}
        for i,r in enumerate(part):
            key=m,r["run"],r["id"]
            bx=q[key]
            if any(l!=h for l,h in bx.values()):
                admissible=[(e,p) for e in range(int(bx["edge"][0]),int(bx["edge"][1])+1)
                            for p in range(int(bx["pop"][0]),int(bx["pop"][1])+1) if e<=p]
                variable.append((i,admissible))
            for k in ("edge","pop"):
                r[k]=bx[k][0]
                changes[k]["certain_lost"]+=int(clock[key][k] and not bx[k][1])
                changes[k]["possible_lost"]+=int(clock[key][k] and not bx[k][0])
        base={"tasks":len({r["id"] for r in part}),"episodes":len(part),
              "uncertain_episodes":len(variable),"changed_vs_time":changes}
        if not variable:
            t,_=summary(part)
            out[m]={**base,"methods":t}
            selected.extend(part)
        else:
            assert len(variable)<=6
            scenarios=[]
            for assignment in product(*(a for _,a in variable)):
                mod=[r.copy() for r in part]
                for (i,_),(e,p) in zip(variable,assignment):
                    mod[i]["edge"],mod[i]["pop"]=map(bool,(e,p))
                t,_=summary(mod)
                scenarios.append({"fourths":t["EDGE"]["fourths"],"hits":t["EDGE"]["fourth_hits"],
                                  "F1":t["EDGE"]["mean_F1"],"EDGE_minus_MATCH": t["EDGE"]["mean_F1"]-t["MATCH"]["mean_F1"]})
            out[m]={**base,"possible_scenarios":len(scenarios),"outer_bounds":
                    {k:[min(s[k] for s in scenarios),max(s[k] for s in scenarios)] for k in scenarios[0]}}
    assert all(not out[m]["uncertain_episodes"] for m in PRIMARY)
    pooled={name:{k:mean(out[m]["methods"][name][k] for m in PRIMARY) for k in ("mean_F1","mean_P","mean_R")}
            |{k:sum(out[m]["methods"][name][k] for m in PRIMARY) for k in ("slots","fourths","fourth_hits","TP")}
            for name in out[PRIMARY[0]]["methods"]}
    ci=resample([r for r in selected if r["method"] in PRIMARY],PRIMARY)
    assert isclose(ci["delta"],pooled["EDGE"]["mean_F1"]-pooled["MATCH"]["mean_F1"],abs_tol=1e-12)
    result={"systems":out,"pooled":pooled,"conditional_case_bootstrap":ci,
            "delta_vs_time":{k:pooled["EDGE"][k]-history["pooled"]["EDGE"][k] for k in ("mean_F1","fourths","fourth_hits")}}
    name="results-refined.json" if refined else "results.json"
    if verify:
        assert result==read_json(ROOT/name)
    else:
        (ROOT/name).write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(name,"main",ci["delta"],"hits/reads",pooled["EDGE"]["fourth_hits"],pooled["EDGE"]["fourths"],
          "vs time",result["delta_vs_time"],"uncertain LocAgent",out["locagent"]["uncertain_episodes"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    p.add_argument("--refined",action="store_true")
    a=p.parse_args()
    score(a.verify,a.refined)
    if a.verify and not a.refined and (ROOT/"results-refined.json").exists():
        score(True,True)
