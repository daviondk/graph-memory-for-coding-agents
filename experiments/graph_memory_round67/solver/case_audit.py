"""Replay each distinct workspace with a pytest observation hook, retaining original parameter indices."""
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

import grade
from cohort import HERE,MODES,content,h,read,save

HOOK="""
import json as _qa_json
_qa_rows = {}
def pytest_collection_modifyitems(session,config,items):
    for number,item in enumerate(items):
        _qa_rows[item.nodeid] = number
def pytest_runtest_logreport(report):
    if report.when == "call" or report.failed:
        why=None
        if report.failed:
            message=getattr(getattr(report.longrepr,"reprcrash",None),"message","unknown")
            why="assertion" if message.startswith("assert ") or "AssertionError" in message else message.split(":")[0][:48]
        with open(_QA_LOG,"a",encoding="utf-8") as file:
            file.write(_qa_json.dumps([_qa_rows.get(report.nodeid),report.outcome,why])+"\\n")
"""


def run(q,relative,source):
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".case-") as raw:
        logfile=Path(raw)/"calls.jsonl"
        def instrument(path):
            original=content(path)
            if path=="conftest.py":
                return original+b"\n"+("_QA_LOG="+repr(str(logfile))+HOOK).encode()
            return original
        with patch.object(grade,"content",instrument):
            summary=grade.run_hidden(q,relative,source)
        rows=[json.loads(line) for line in logfile.read_bytes().splitlines()] if logfile.exists() else []
    ids=[i for i in range(q["n"]) if i not in q["public"]]
    result={str(k):["not_completed",None] for k in ids}
    for number,outcome,cause in rows:
        assert number is not None
        result[str(ids[number])]=[outcome,cause]
    if summary["pass_all"]:assert all(s=="passed" for s,_ in result.values())
    if not summary["limit"]:assert sum(s=="passed" for s,_ in result.values())==summary["passed"]
    return dict(limit=summary["limit"],pass_all=summary["pass_all"],cases=result)


def main():
    old=read(HERE/"results.json")["tasks"]
    inputs={(a["id"],a["mode"]):a for a in map(json.loads,(HERE/"changes.jsonl").read_bytes().splitlines())}
    full={}
    for q in read(HERE/"roster.json")["tasks"]:
        sid=q["id"]
        blobs={"baseline":run(q,None,None)}
        mapping={}
        for arm in MODES:
            r=inputs[sid,arm]
            key="baseline"
            p=r["chosen"]
            if p is not None:
                candidate,status=grade.apply(content(p).decode("utf8"),r["edit"])
                if candidate is not None:
                    key=h(p+"\0"+candidate)
                    if key not in blobs:blobs[key]=run(q,p,candidate)
            mapping[arm]=key
            assert blobs[key]["pass_all"]==old[sid]["variants"][arm]["tests"]["pass_all"]
        assert blobs["baseline"]["pass_all"]==old[sid]["baseline"]["pass_all"]
        full[sid]=dict(arm_to_run=mapping,runs=blobs)
    save(HERE/"case_outcomes.json",full)
    print("Individually observed original hidden parameter rows on",len(full),"tasks and",sum(len(v["runs"]) for v in full.values()),"distinct workspaces.")

if __name__=="__main__":
    main()
