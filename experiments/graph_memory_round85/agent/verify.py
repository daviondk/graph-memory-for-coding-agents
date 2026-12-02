"""Replay the released experiment without checkout, Docker, GPU or network."""
from collections import Counter
import argparse
import json
from pathlib import Path
from generate import LET
from grade import summarize
from source import ARM,HERE,TASKS,h,read,selections,store

def verify():
    seal=read("seal.json")
    assert all(h((HERE/f).read_bytes())==v for f,v in seal["files"].items())
    calls=read("calls.json.gz")
    rows=read("trajectories.json.gz")
    native=read("native.json.gz")
    expected=set()
    logical=Counter()
    for task,row in zip(TASKS,rows,strict=True):
        assert task["id"]==row["id"] and set(row["arms"])==set(ARM)
        k=row["planner"]
        expected.add(k)
        logical["plan"]+=1
        assert selections(calls[k]["reply"],row["term_menu"])==row["terms"]
        opening=row["opening"].split(":")[0]
        groups=row["groups"]
        assert row["memory"]["Latest"]==(groups[-1:] if opening in groups[-1] else [])
        assert row["memory"]["History"]==[g for g in groups if opening in g]
        for arm,a in row["arms"].items():
            permitted=row["candidates"]
            choices=[]
            for key,order in zip(a["route"],(permitted,permitted[::-1]),strict=True):
                expected.add(key)
                logical["route"]+=1
                reply=calls[key]["reply"].strip()
                choices.append(order[LET.index(reply)] if len(reply)==1 and reply in LET[:len(order)] else None)
            assert choices==a["choices"]
            if choices[0] and choices[0]==choices[1]:
                assert a["second"]==choices[0]
            assert sorted([a["second"],row["opening"]])==sorted(a["windows"])
            expected.add(a["editor"])
            logical["edit"]+=1
            if a["status"]=="valid":
                reply=json.loads(calls[a["editor"]]["reply"])
                mapped=[]
                for label,start,end,replacement in reply:
                    k=a["windows"]["AB".index(label)]
                    assert set(range(start,end+1))<=set(row["views"][k])
                    mapped.append([k.split(":")[0],start,end,replacement])
                assert mapped==a["edits"]
            else:
                assert a["edits"]==[]
        receipt=native[task["id"]]
        if "runs" in receipt:
            for v in receipt["runs"].values():
                assert set(v.get("states",{}).values())<={"failed","passed","skipped"}
                assert set(v.get("states",{}))<=set(v.get("nodes",[]))
    assert logical=={"plan":12,"route":72,"edit":36} and expected==set(calls) and len(calls)==seal["physical_calls"]
    assert all(v["key"]==k and v["prompt_sha"]==k.rsplit("|",1)[1] and v["cached"]==0 and
               v["budget"]==(2400 if "|edit|" in k else 1280) for k,v in calls.items())
    store("results.json",summarize(native),True)
    result=read("results.json")
    print(f"Verified 12 tasks, {len(calls)} native model calls, {result['validated']} validated, success {result['passed']}.")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="default compact offline receipt replay")
    cli.add_argument("--source-dir",type=Path,help="add independent upstream verification from three local bare checkouts")
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    verify()
    if args.source_dir:
        import source,generate,grade,diagnostics
        source.ROOT=args.source_dir.resolve()
        generate.verify()
        grade.verify()
        store("diagnostics.json.gz",diagnostics.diagnostics(),True)

