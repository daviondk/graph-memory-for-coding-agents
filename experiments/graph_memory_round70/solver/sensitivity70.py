"""Post hoc reference calibration and a stricter, nonoverlapping direct-test score."""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0,str(Path(__file__).resolve().parent))
from design70 import HERE, MODES, digest, js, old, safe69, save
from grade69 import patch


def bin_worker(job):
    # The sole amendment for Python/116 is one pure integer-formatting builtin.
    import psutil
    cmd=[sys.executable,"-I","-B",str(Path(__file__).resolve()),"--child"]
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    child=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
    start=time.monotonic()
    stage=json.dumps(job).encode()
    while True:
        try:
            out,errs=child.communicate(stage,timeout=.05)
            assert child.returncode==0,errs[-120:]
            return json.loads(out)
        except subprocess.TimeoutExpired:
            stage=None
        try: rss=psutil.Process(child.pid).memory_info().rss
        except psutil.NoSuchProcess: rss=0
        if rss>190*1024**2 or time.monotonic()-start>3:
            child.kill()
            child.communicate()
            return dict(status="worker_budget")


def inline(c):
    ret=set()
    for first in re.finditer(r"\b"+re.escape(c["entry"])+r"\s*\(",c["description"]):
        for k in range(first.end(),len(c["description"])):
            if c["description"][k]!=")": continue
            try:
                expr=ast.parse(c["description"][first.start():k+1],mode="eval").body
                arg=repr(tuple(ast.literal_eval(v) for v in expr.args))
            except (ValueError,SyntaxError,AttributeError): continue
            ret.add(arg)
            break
    return ret


def measure():
    assert all(digest((HERE/n).read_bytes())==v for n,v in js("decision-seal.json").items())
    roster=js("roster.json")
    buf=urlopen(old.URL,timeout=30).read()
    assert digest(buf)==roster["raw_sha256"]
    raw={r["task_id"]:r for r in map(json.loads,buf.splitlines()) if r["task_id"] in set(roster["selected"])}
    logs=js("decisions.json")
    original_scores={r["id"]:r["by_mode"] for r in js("case-results.json.gz")}
    report={}
    for c in js("panel.json.gz"):
        q=c["id"]
        row=raw[q]
        official=row["test"]
        public_all={x["args"] for x in safe69.literals(row["example_test"])[0]}
        public_six={x["args"] for x in c["observations"]}
        shown=inline(c)
        direct=[x for x in safe69.literals(official)[0] if x["args"] not in public_six]
        strict=[x for x in direct if x["args"] not in public_all|shown]
        bin_case=q=="Python/116"
        if bin_case: safe69.PURE.add("bin")
        runner=bin_worker if bin_case else safe69.sandbox
        candidates={"original":c["source"]}
        for m in MODES:
            h=logs[q]["assignment"][m]["call"]
            candidates[m]=patch(c,logs[q]["calls"][h]["text"])[0]
        if bin_case:
            candidates["canonical"]=(row["declaration"].rstrip()+"\n"+row["canonical_solution"].rstrip()+"\n").lstrip("\n")
        scores={}
        for src in set(candidates.values()):
            if src is None: scores[src]={"literal":0,"full":False};continue
            checks=runner(dict(source=src,entry=c["entry"],cases=strict))
            full=runner(dict(source=src,entry=c["entry"],suite=official))
            assert checks["status"]==full["status"]=="ok"
            scores[src]={"literal":sum(x["match"] for x in checks["observations"]),"full":full["passed"]}
        results={k:scores[v] for k,v in candidates.items()}
        if not bin_case:
            assert all(original_scores[q][m]["full"]==results[m]["full"] for m in candidates)
        else:
            assert results["canonical"]["full"]
            safe69.PURE.remove("bin")
        report[q]=dict(strict_n=len(strict), six_n=len(direct), overlap_other_public=sum(x["args"] in public_all for x in direct),
                       overlap_description=sum(x["args"] in shown for x in direct),results=results)
    totals={m:dict(full=sum(v["results"][m]["full"] for v in report.values()),strict_literal=sum(v["results"][m]["literal"] for v in report.values()))
            for m in ("original",*MODES)}
    return dict(items=report,totals=totals,strict_n=sum(v["strict_n"] for v in report.values()),
                canonical_corrected=True,individual_fix_last_only="Python/116")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--child",action="store_true")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if args.child:
        safe69.PURE.add("bin")
        print(json.dumps(safe69.worker(json.loads(sys.stdin.buffer.read())),ensure_ascii=True))
    else:
        d=measure()
        if args.verify: assert d==js("sensitivity.json")
        else: save("sensitivity.json",d)
        print(d["strict_n"],d["totals"])
