"""Freeze the complement of R67 and a bounded selector for previously executed public examples."""
import json
import importlib.util
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round67/solver"
sys.path.insert(0,str(OLD))
import cohort
import run as runner
grader_spec=importlib.util.spec_from_file_location("r67_pinned_grader",OLD/"grade.py")
grader=importlib.util.module_from_spec(grader_spec)
grader_spec.loader.exec_module(grader)
assert grader.__file__==str(OLD/"grade.py") and hasattr(grader,"apply")
from cohort import content,h,read,save
MODES=("none","recent","witness","all")

def build():
    earlier=read(OLD/"roster.json")
    assert cohort.build()==earlier
    known={q["id"] for q in earlier["tasks"]}
    tasks=[]
    for name in earlier["eligible"]:
        if name in known:continue
        fixture=content(f"json_testcases/{name}.json")
        test=content(f"python_testcases/test_{name}.py")
        tasks.append(dict(id=name,public=[0,1],n=len(fixture.splitlines()),fixtures_sha256=h(fixture),test_sha256=h(test)))
    assert len(tasks)==11 and all(q["n"]>=5 for q in tasks)
    return dict(tasks=tasks,candidates=earlier["candidates"],source=cohort.PIN,previous_roster=h((OLD/"roster.json").read_bytes()))

def witnesses(events,mode):
    if mode=="none":return []
    if mode=="all":return list(events)
    if mode=="recent":return events[-1:]
    def score(event):
        a,b=event["before"],event["after"]
        if a["match"] and not b["match"]:priority=4
        elif not b["match"] and a["signature"]!=b["signature"]:priority=3
        elif not b["match"]:priority=2
        elif not a["match"]:priority=1
        else:priority=0
        return priority,event["index"]
    return [max(events,key=score)]

if __name__=="__main__":
    roster=build();save(HERE/"roster.json",roster)
    print([x["id"] for x in roster["tasks"]],sum(t["n"]-2 for t in roster["tasks"]),"withheld test parameters")
