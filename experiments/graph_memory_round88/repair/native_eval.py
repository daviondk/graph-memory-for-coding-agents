"""Evaluate the sealed edits on the same independently validated author tests as R85."""
import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
from intervention import ARMS, BASE, HERE, blind, h, persist, read
import importlib.util
spec=importlib.util.spec_from_file_location('r85_native_grader',BASE/'grade.py')
grader=importlib.util.module_from_spec(spec)
spec.loader.exec_module(grader)
from produce import verify as sealed


def run():
    sealed(False)
    rows=read(HERE/"proposals.json.gz")
    grader.ARM=ARMS
    outcomes={}
    journal=HERE/".pytest.jsonl"
    if journal.exists():
        outcomes={r["task"]:r["data"] for r in map(json.loads,journal.read_bytes().splitlines())}
    for t in blind.TASKS:
        name=t["id"]
        if name in outcomes:
            continue
        r=rows[name]
        obj,meta=grader.materials(t,{"arms":r["arms"],"source_sha":r["evidence"]["source_sha"]})
        assert obj and "parent" in obj["versions"] and "author" in obj["versions"]
        cmd=["docker","run","--rm","-i","--network","none","--read-only","--cap-drop","ALL",
             "--security-opt","no-new-privileges","--user","65534:65534","--pids-limit","96",
             "--memory","800m","--cpus","2","--tmpfs","/work:rw,nosuid,nodev,size=150m,mode=1777",
             "--tmpfs","/tmp:rw,nosuid,nodev,size=32m,mode=1777","-w","/work","-e","PYTHONDONTWRITEBYTECODE=1",
             "--entrypoint","python",grader.IMAGE,"-c",obj["runner"]]
        body=json.dumps(obj).encode()
        proc=subprocess.run(cmd,input=gzip.compress(body),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=820)
        if proc.returncode:
            raise RuntimeError(proc.stderr[-1500:])
        marker=b"R85_NATIVE_RESULT "
        assert marker in proc.stdout
        meta["runs"]=json.loads(gzip.decompress(base64.b64decode(proc.stdout.split(marker)[-1].strip())))
        print(name,[(k,len(v.get("nodes",[]))) for k,v in meta["runs"].items()],flush=True)
        record={"task":name,"data":meta}
        with journal.open("ab") as f:
            f.write((json.dumps(record)+"\n").encode())
        outcomes[name]=meta
    persist(HERE/"native.json.gz",outcomes)
    journal.unlink()
    persist(HERE/"results.json",summarize())
    verify()


def complete(v):
    return not v.get("error") and not v["collection"] and v["exit"] in (0,1) and v["nodes"] and len(v["nodes"])==len(set(v["nodes"])) and set(v["nodes"])==set(v["states"])


def summarize():
    rows=read(HERE/"proposals.json.gz")
    native=read(HERE/"native.json.gz")
    before=read(BASE/"native.json.gz")
    calls=read(HERE/"calls.json.gz")
    tasks={}
    assert set(rows)==set(native)==set(before)
    counts=Counter()
    for t in blind.TASKS:
        name=t["id"]
        row=rows[name]
        m=native[name]
        runs=m["runs"]
        parent,author=(runs[k] for k in ("parent","author"))
        # Reproduce all base and reference test outcomes. Collection and node sets matter.
        for key in ("parent","author"):
            old=before[name]["runs"][key]
            assert complete(runs[key]) and complete(old)
            assert set(runs[key]["nodes"])==set(old["nodes"]) and runs[key]["states"]==old["states"]
        assert set(parent["nodes"])==set(author["nodes"]) and m["test_sha"]==before[name]["test_sha"]
        f2p={k for k in parent["nodes"] if parent["states"][k]=="failed" and author["states"][k]=="passed"}
        p2p={k for k in parent["nodes"] if parent["states"][k]==author["states"][k]=="passed"}
        assert f2p
        rec={"repo":t["repo"],"parent":t["parent"],"target":t["target"],"fail_to_pass":sorted(f2p),"pass_to_pass":len(p2p),
             "arms":{},"resolved":{}}
        for a,s in row["arms"].items():
            v=runs[m["mapping"][a]]
            passed={k for k,z in v.get("states",{}).items() if z=="passed"}
            resolved=bool(complete(v) and set(v["nodes"])==set(parent["nodes"]) and (p2p|f2p)<=passed)
            rec["resolved"][a]=resolved
            rec["arms"][a]=dict(second=s["second"],status=s["status"],f2p_pass=len(f2p&passed),lost_p2p=len(p2p-passed),
                                       prompt=s["prompt"],patch_sha=h(json.dumps(s["edits"])),fallback=s["fallback"])
        tasks[name]=rec
        counts.update(tests=len(parent["nodes"]),physical_pytest=len(runs),f2p=len(f2p),p2p=len(p2p),
                      physical_node_status=sum(len(v.get("states",{})) for v in runs.values()))
    results=list(tasks.values())
    comparisons={}
    for a,b in (("FileFlat","FileStatic"),("DefinitionFlat","DefinitionStatic"),("FileFlat","Direct"),("DefinitionFlat","Direct")):
        diff=[r for r in results if r["arms"][a]["second"]!=r["arms"][b]["second"]]
        patches=[r for r in results if r["arms"][a]["patch_sha"]!=r["arms"][b]["patch_sha"]]
        comparisons[a+"-"+b]=dict(all=grader.paired(results,a,b),different_windows=len(diff),different_edits=len(patches),
                         affected_only=grader.paired(diff,a,b),by_project={repo:grader.paired([r for r in results if r["repo"]==repo],a,b)
                        for repo in sorted({r["repo"] for r in results})})
    resources=dict(logical_calls=60,physical_calls=len(calls),input_tokens=sum(c["budget"] for c in calls.values()),
                   output_tokens=sum(c["generated"] for c in calls.values()),seconds=sum(c["seconds"] for c in calls.values()),
                   cap_512=sum(c["generated"]==512 for c in calls.values()),cache_tokens=sum(c["cached"] for c in calls.values()))
    return dict(tasks=tasks,totals=counts,image=grader.IMAGE,comparisons=comparisons,resources=resources,
                passed={a:sum(r["resolved"][a] for r in results) for a in ARMS},
                target_tests_passed={a:sum(r["arms"][a]["f2p_pass"] for r in results) for a in ARMS},
                p2p_regressions={a:sum(r["arms"][a]["lost_p2p"] for r in results) for a in ARMS})


def verify():
    sealed(False)
    expected=read(HERE/"results.json")
    assert expected==summarize()
    print("Validated",len(expected["tasks"]),"paired tasks,",expected["totals"],expected["passed"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("requires assertions")
    run() if args.collect else verify()
