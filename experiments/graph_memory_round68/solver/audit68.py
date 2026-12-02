"""Replay each distinct checkout with author pytest and verify which public evidence the four arms received."""
from collections import Counter
import json
from unittest.mock import patch
from design68 import HERE,MODES,OLD,content,grader,h,read,save
import case_audit as original_audit

def rank(event):
    a=event["before"]; b=event["after"]
    change=a["signature"]!=b["signature"]
    return (4 if a["match"] and not b["match"] else 3 if change and not b["match"] else 2 if not b["match"] else 1 if not a["match"] else 0,event["index"])

def public_check(q,case):
    ev=case["events"]
    if case["first"]["chosen"] is None: return
    assert len(ev)==2 and [e["index"] for e in ev]==[0,1]
    expected=dict(none=[],all=[0,1],recent=[1],witness=[max(ev,key=rank)["index"]])
    for m in MODES:assert case["arms"][m]["shown"]==expected[m]

def main():
    roster=read(HERE/"roster.json"); raw=read(HERE/"decisions.json"); results=read(HERE/"results.json")
    calls=read(HERE/"calls.json")
    bound={}; counters={m:Counter() for m in ("baseline","first",*MODES)}
    details={m:Counter() for m in MODES}; chosen_ranks=Counter();codes=Counter()
    for q in roster["tasks"]:
        sid=q["id"]; r=raw[sid]; scores=results["tasks"][sid]; public_check(q,r)
        codes.update(score["kind"] for obs in r["events"] for score in (obs["before"],obs["after"]))
        if r["events"]:chosen_ranks[max(r["events"],key=rank)["index"]]+=1
        modes={"first":r["first"],**r["arms"]}
        with patch.object(original_audit,"grade",grader),patch.object(grader,"HERE",HERE),patch.object(original_audit,"HERE",HERE):
            cache={"baseline":original_audit.run(q,None,None)}; mapping={}
            for m,info in modes.items():
                target=info["chosen"];candidate=None
                if target:
                    candidate,stat=grader.apply(content(target).decode("utf8"),info["edit"])
                    assert stat==scores["modes"][m]["status"]
                key=h(target+"\0"+candidate) if candidate is not None else "baseline"
                if key not in cache:cache[key]=original_audit.run(q,target,candidate)
                mapping[m]=key
                assert cache[key]["pass_all"]==scores["modes"][m]["hidden"]["pass_all"]
                if m!="first":
                    details[m]["changed_file"]+=target!=r["first"]["chosen"]
                    details[m]["explicit_keep"]+=info["keep"]
                    details[m]["identical_submission"]+=key==mapping["first"]
                    details[m]["selected_target"]+=scores["modes"][m]["correct_file"]
                    details[m]["newly_located"]+=scores["modes"][m]["correct_file"] and not scores["modes"]["first"]["correct_file"]
                    details[m]["lost_location"]+=not scores["modes"][m]["correct_file"] and scores["modes"]["first"]["correct_file"]
        for m in counters:
            entry=cache[mapping[m] if m!="baseline" else "baseline"]
            counters[m].update(s for s,_ in entry["cases"].values())
        bound[sid]=dict(arm_to_run=mapping,runs=cache)
    assert all(sum(count.values())==70 for count in counters.values())
    record=dict(tasks=bound,deduplicated_workspaces=sum(len(x["runs"]) for x in bound.values()),parameters=counters,
                second_action=details,public_state_kinds=codes,witness_ordinals=chosen_ranks)
    save(HERE/"case_outcomes.json",record)
    print(record["deduplicated_workspaces"],"distinct checkouts;",counters,details)
if __name__=="__main__":
    main()
