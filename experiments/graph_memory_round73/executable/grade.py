"""Grade sealed code by the original literal unittest method and cross-check projected executions."""
import ast
import builtins
from collections import Counter
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import time
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from sources import ARMS,LOCAL,get,one,read,sha,store
sys.path.insert(0,str(HERE.parents[1]/"graph_memory_round69/solver"))
import safe69

def oracle_worker(job):
    body=job["body"]
    if not safe69.validate(body):raise ValueError("unapproved function")
    src=compile(body,"<candidate>","exec")
    entry=job["entry"]
    methods=[]
    for rec in job["cases"]:
        node=ast.parse(rec["source"],mode="eval").body
        assert isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr in {"assertTrue","assertFalse","assertEqual"} and node.func.value.id=="self"
        assert not node.keywords
        actual=[item for item in node.args if isinstance(item,ast.Call)]
        assert len(actual)==1 and actual[0].func.id==entry and not actual[0].keywords
        for atom in actual[0].args+[arg for arg in node.args if arg is not actual[0]]:ast.literal_eval(atom)
        methods.append((rec["name"],compile(ast.Expression(node),"<author-test>","eval")))
    def allow(name,*a,**kw):
        if name not in safe69.MODULES:raise PermissionError
        return safe69.MODULES[name]
    allowed={k:getattr(builtins,k) for k in safe69.PURE};allowed["__import__"]=allow
    env={"__builtins__":allowed}
    def deny(event,args):
        if event=="open" or event.startswith(("socket.","subprocess.","ctypes.","winreg.","os.")):raise PermissionError
    tester=unittest.TestCase()
    sys.addaudithook(deny)
    exec(src,env)
    env["self"]=tester
    result={}
    for name,predicate in methods:
        steps=0
        def trace(frame,event,arg):
            nonlocal steps
            if event=="line" and frame.f_code.co_filename=="<candidate>":
                steps+=1
                if steps>450000:raise RuntimeError("step_limit")
            return trace
        sys.settrace(trace)
        try:
            eval(predicate,env)
            result[name]=True
        except BaseException:
            result[name]=False
        finally:sys.settrace(None)
    return result

def original(body,entry,records):
    import psutil
    negative={r["name"]:False for r in records}
    if not body:return negative,"unapproved_source"
    data=json.dumps(dict(body=body,entry=entry,cases=records)).encode()
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    proc=subprocess.Popen([sys.executable,"-I","-B",str(HERE/"grade.py"),"worker"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
    t=time.monotonic(); child=psutil.Process(proc.pid);first=True
    while True:
        try:
            out,err=proc.communicate(input=data if first else None,timeout=.07)
            if proc.returncode:return negative,"worker_failure"
            return json.loads(out),"ok"
        except subprocess.TimeoutExpired:first=False
        try:mem=child.memory_info().rss
        except psutil.NoSuchProcess:mem=0
        if time.monotonic()-t>3 or mem>190*1024*1024:
            proc.kill();proc.communicate()
            return negative,"worker_budget"

def summary(results, a,b):
    ids=sorted(results)
    diffs=[int(results[s][a]["all_hidden"])-int(results[s][b]["all_hidden"]) for s in ids]
    win,lose=diffs.count(1),diffs.count(-1);n=win+lose
    rng=random.Random(730317)
    samples=sorted(sum(rng.choices(diffs,k=len(diffs)))/len(diffs) for _ in range(10000))
    return dict(n=len(diffs),wins=win,losses=lose,difference=sum(diffs)/len(diffs),ci95=[samples[249],samples[9749]],
        mcnemar_exact=min(1.,2*sum(math.comb(n,j) for j in range(min(win,lose)+1))/2**n),
        zero_discord_upper_95=(1-.025**(1/len(ids))) if not n else None)

def grade():
    import study
    assert study.hashes(("decisions.json.gz","draft-seal.json","final-hardware.json","grade.py"))==read(HERE/"decision-seal.json")
    roster=read(HERE/"roster.json");drafts=read(HERE/"drafts.json.gz")
    evidence=read(HERE/"evidence.json.gz");index=read(HERE/"plan-index.json.gz")
    decisions=read(HERE/"decisions.json.gz")
    results={};logs={};counts=Counter();audit=Counter()
    for slug in roster["selected"]:
        _,meta,_,records=one(slug)
        assert meta==roster["candidates"][slug]
        public=list(meta["public"]);hidden=list(meta["heldout"])
        assert set(public).isdisjoint(hidden)
        text=drafts[slug]["text"];programs={"draft":text}
        for m in ARMS:
            c=decisions[slug][index[slug]["arms"][m]["sha"]]["text"]
            programs[m]=text if c.strip()=="KEEP" else c
        cache={};results[slug]={}
        for mode,code in programs.items():
            body=study.source(code,meta["entry"])
            key=sha(body) if body else "unapproved"
            if key not in cache:
                labels,status=original(body,meta["entry"],records)
                lite=[{k:v for k,v in x.items() if k not in ("source",)} for x in records]
                expected=study.measure(code,meta["entry"],lite)
                projected={r["name"]:r["match"] for r in expected["observations"]}
                audit["independent_files"]+=1;audit["independent_method_evaluations"]+=len(labels)
                mismatched=[n for n in labels if labels[n]!=projected[n]]
                audit["different_method_outcomes"]+=len(mismatched)
                cache[key]=dict(labels=labels,original_status=status,projected_status=expected["status"],mismatched=mismatched)
            labels=cache[key]["labels"]
            h=sum(labels[k] for k in hidden);p=sum(labels[k] for k in public)
            results[slug][mode]=dict(code_hash=key,all_hidden=h==len(hidden),all_tests=h+p==len(records),
                hidden_pass=h,hidden_n=len(hidden),public_pass=p,public_n=len(public),status=cache[key]["original_status"])
        logs[slug]=cache
        base=[r["match"] for r in evidence[slug]["records"]]
        counts["two_outcomes"]+=bool(any(base) and not all(base))
        counts["different_evidence"]+=evidence[slug]["selected"]["recent_pair"]!=evidence[slug]["selected"]["nearby_pair"]
        counts["different_final_code"]+=results[slug]["recent_pair"]["code_hash"]!=results[slug]["nearby_pair"]["code_hash"]
    modes=("draft",)+ARMS;agg={}
    for arm in modes:
        a=[r[arm] for r in results.values()]
        total=sum(q["hidden_n"] for q in a)
        agg[arm]=dict(all_hidden=sum(x["all_hidden"] for x in a),all_tests=sum(x["all_tests"] for x in a),
            hidden_pass=sum(x["hidden_pass"] for x in a),hidden_n=total,macro=sum(x["hidden_pass"]/x["hidden_n"] for x in a)/len(a),
            recovery_vs_draft=summary(results,arm,"draft"))
    cs={f"nearby_vs_{arm}":summary(results,"nearby_pair",arm) for arm in ("empty","last_failure","recent_pair")}
    physical=[*drafts.values(),*(c for s in decisions.values() for c in s.values())]
    totals=dict(physical=len(physical),draft_calls=len(drafts),final_calls=len(physical)-len(drafts),
        n_input=sum(c["n_input"] for c in physical),n_output=sum(c["n_output"] for c in physical),
        output_cap=sum(c["n_output"]>=320 for c in physical),transport_errors=sum(len(c["transport_errors"]) for c in physical),
        missing=sum(not c["text"] for c in physical),seconds=sum(c["elapsed_s"] or 0 for c in physical))
    final=dict(n=len(results),methods=sum(v["draft"]["hidden_n"]+v["draft"]["public_n"] for v in results.values()),counts=counts,metrics=agg,contrasts=cs,
        empirical_union=sum(any(m["all_hidden"] for m in r.values()) for r in results.values()),audit=audit,usage=totals,decision_seal=sha((HERE/"decision-seal.json").read_bytes()))
    store(HERE/"by-task.json.gz",results);store(HERE/"test-outcomes.json.gz",logs);store(HERE/"results.json",final)
    print(json.dumps(final,indent=2))

if __name__=="__main__":
    if sys.argv[1:]==["worker"]:
        print(json.dumps(oracle_worker(json.load(sys.stdin))))
    else:grade()
