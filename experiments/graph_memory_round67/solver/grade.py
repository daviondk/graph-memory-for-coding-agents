"""Run the original pytest assertions on all and only withheld parameter rows after prediction seal."""
import argparse
import ast
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

import psutil
from cohort import HERE,MODES,REPO,content,h,read,save

ALLOWED={"abs","all","any","bool","dict","enumerate","float","int","len","list","max","min","range","reversed","round","set","sorted","str","sum","tuple","zip"}
METHODS={"add","append","extend","get","index","insert","items","join","keys","pop","remove","reverse","setdefault","sort","values","copy","count"}
BANNED={"open","eval","exec","compile","input","getattr","setattr","delattr","globals","locals","vars","breakpoint","help","exit","quit","__import__"}
FORBIDDEN=(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal,ast.ClassDef,ast.AsyncFunctionDef,ast.Lambda,ast.With,ast.Try)

def apply(src,edit):
    if not edit: return None,"absent"
    lines=src.splitlines(keepends=True)
    i=edit["line"]-1
    if not 0<=i<len(lines) or lines[i].rstrip("\r\n")!=edit["before"]:return None,"source_mismatch"
    old=lines[i].rstrip("\r\n")
    new=edit["after"]
    if new==old:return None,"unchanged"
    if not old.strip() or old.lstrip().startswith("#") or len(new)>360 or "\n" in new or "\r" in new:
        return None,"invalid_line"
    original=ast.parse(src)
    if not any(isinstance(n,ast.FunctionDef) and n.lineno<i+1<=n.end_lineno for n in ast.walk(original)):
        return None,"outside_function"
    lines[i]=new+lines[i][len(old):]
    candidate="".join(lines)
    try: tree=ast.parse(candidate);compile(tree,"candidate","exec")
    except (SyntaxError,ValueError):return None,"syntax"
    # The unmodified, trusted algorithm remains executable. Restrict changes to its
    # vocabulary plus common pure operations and reject added reflective capabilities.
    old_tree=list(ast.walk(original))
    permitted={n.id for n in old_tree if isinstance(n,ast.Name)}|{n.arg for n in old_tree if isinstance(n,ast.arg)}|{n.name for n in old_tree if isinstance(n,ast.FunctionDef)}|ALLOWED
    attrs={n.attr for n in old_tree if isinstance(n,ast.Attribute)}|METHODS
    for n in ast.walk(tree):
        if getattr(n,"lineno",None)!=i+1:continue
        if isinstance(n,FORBIDDEN) or (isinstance(n,ast.Name) and (n.id in BANNED or n.id.startswith("_") or n.id not in permitted)) or (isinstance(n,ast.Attribute) and (n.attr.startswith("_") or n.attr not in attrs)):
            return None,"outside_allowed_edit"
    if re.search(r'dunder|__|;|\\x|\\u',new,re.I):return None,"outside_allowed_edit"
    return candidate,"applied"

def run_hidden(q,edited_path=None,patched=None):
    target=q["id"]
    held=q["n"]-len(q["public"])
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".pytest-") as raw:
        folder=Path(raw)
        for directory in ("python_programs","python_testcases","json_testcases"):
            (folder/directory).mkdir()
        for rel in ("conftest.py","python_testcases/load_testdata.py",f"python_testcases/test_{target}.py",f"python_programs/{target}.py"):
            (folder/rel).write_bytes(content(rel))
        if patched is not None:
            (folder/edited_path).write_text(patched,"utf8",newline="\n")
        original=content(f"json_testcases/{target}.json")
        test=content(f"python_testcases/test_{target}.py")
        assert h(original)==q["fixtures_sha256"] and h(test)==q["test_sha256"]
        rows=original.splitlines(keepends=True)
        assert len(rows)==q["n"]
        (folder/f"json_testcases/{target}.json").write_bytes(b"".join(row for i,row in enumerate(rows) if i not in q["public"]))
        env=dict(os.environ,PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONDONTWRITEBYTECODE="1")
        # No model-written file outside python_programs/ and no runtime credentials.
        env={k:v for k,v in env.items() if not re.search("TOKEN|SECRET|PASSWORD|API.?KEY",k,re.I)}
        cmd=[sys.executable,"-B","-m","pytest","-q","-p","no:cacheprovider","--disable-warnings","--junitxml=out.xml",f"python_testcases/test_{target}.py"]
        started=time.monotonic()
        limit=None
        with open(os.devnull,"wb") as stream:
            proc=subprocess.Popen(cmd,cwd=folder,env=env,stdout=stream,stderr=stream)
            worker=psutil.Process(proc.pid)
            while proc.poll() is None:
                if time.monotonic()-started>10:limit="timeout"
                try:
                    if worker.memory_info().rss>320*1024*1024:limit="memory_limit"
                except psutil.NoSuchProcess:break
                if limit:
                    proc.kill();break
                time.sleep(.025)
            code=proc.wait()
        summary=dict(total=held,passed=0,failed=0,errors=0,skipped=0,exit=code,limit=limit)
        xml=folder/"out.xml"
        if xml.exists() and not limit:
            cases=list(ET.parse(xml).iter("testcase"))
            for case in cases:
                kind="failed" if case.find("failure") is not None else "errors" if case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
                summary[kind]+=1
        summary["pass_all"]=bool(code==0 and summary["passed"]==held and not limit and not (summary["failed"] or summary["errors"] or summary["skipped"]))
        return summary

def grade():
    seal=read(HERE/"seal.json")
    assert all(h((HERE/f).read_bytes())==x for f,x in seal["files"].items())
    roster=read(HERE/"roster.json")
    ledger={(r["id"],r["mode"]):r for r in map(json.loads,(HERE/"changes.jsonl").read_bytes().splitlines())}
    assert len(ledger)==len(roster["tasks"])*len(MODES)
    outcomes={}
    for q in roster["tasks"]:
        baseline=run_hidden(q)
        variants={}; cache={}
        for m in MODES:
            r=ledger[q["id"],m]
            p=r["chosen"]; correct=(p=="python_programs/"+q["id"]+".py")
            canonical=None; status="absent"
            if p is not None:
                assert p in roster["candidates"]
                src=content(p).decode("utf8")
                with (REPO/p).open("rb") as fp:
                    displayed_raw=fp.read(4096)
                assert h(displayed_raw)==r["source_sha256"]
                assert src.encode().startswith(displayed_raw.replace(b"\r\n",b"\n").removesuffix(b"\r"))
                canonical,status=apply(src,r["edit"])
            if correct and canonical:
                digest=h(canonical)
                if digest not in cache:cache[digest]=run_hidden(q,p,canonical)
                tested=cache[digest]
            elif canonical:
                # The official test imports its target by name. Validate the edit
                # by actually testing this other-file checkout as well.
                digest=h(p+"\0"+canonical)
                if digest not in cache:cache[digest]=run_hidden(q,p,canonical)
                tested=cache[digest]
            else:tested=baseline
            variants[m]=dict(chosen=p,location=correct,edit=status,tests=tested,
                             solved=(not baseline["pass_all"]) and tested["pass_all"] and canonical is not None)
        outcomes[q["id"]]=dict(baseline=baseline,variants=variants)
    summary={}
    for mode in MODES:
        units=[x["variants"][mode] for x in outcomes.values()]
        summary[mode]=dict(solved=sum(x["solved"] for x in units),pass_all=sum(x["tests"]["pass_all"] for x in units),
                           correct_files=sum(x["location"] for x in units),edits=dict(Counter(x["edit"] for x in units)))
    paired={}
    for a,b in (("linked","recent"),("linked","names"),("recent","names")):
        d=Counter(int(x["variants"][a]["solved"])-int(x["variants"][b]["solved"]) for x in outcomes.values())
        paired[a+"-"+b]=dict(wins=d[1],losses=d[-1],ties=d[0])
    return dict(tasks=outcomes,n=len(outcomes),baseline_green=sum(x["baseline"]["pass_all"] for x in outcomes.values()),summary=summary,paired=paired)
if __name__=="__main__":
    results=grade(); save(HERE/"results.json",results); print(results["summary"],results["paired"])
