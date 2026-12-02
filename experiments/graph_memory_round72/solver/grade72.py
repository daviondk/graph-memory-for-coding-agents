"""Functional scoring after the predictions were sealed. A complete multi-case file is the atomic judge input."""
from collections import Counter
import math
import random
from util72 import HERE, LOCAL, MODES, digest, normalized, read, upstream, verify_seal, write
from design72 import clean
from safe_runner import sandbox, validate


def patch(src,response):
    lines=src.splitlines();n,sep,s=response.strip().partition("|")
    if not sep or not n.isdigit() or not 1<=int(n)<=len(lines) or not s.strip() or "\n" in s:return None,"format"
    i=int(n)-1
    if not lines[i].strip() or ";" in s or s.strip().endswith("\\") or "__" in s:return None,"outside_statement"
    lines[i]=lines[i][:len(lines[i])-len(lines[i].lstrip())]+s.strip()
    code="\n".join(lines)+"\n"
    if not validate(code):return None,"invalid_or_unapproved"
    return code,"applied" if code!=src else "unchanged"


def execute(src,pairs):
    if not src:return ["invalid_edit"]*len(pairs)
    if not pairs:return []
    res=sandbox(src,[x for _,x,y in pairs],trace=False)
    if len(res["rows"])!=len(pairs):
        if len(pairs)==1:return [res["status"]]
        return [v for pair in pairs for v in execute(src,[pair])]
    return [v["status"] if v["status"]!="ok" else "pass" if normalized(v["out"])==normalized(y) else "wrong" for (_,x,y),v in zip(pairs,res["rows"])]


def paired(rows,left,right):
    a=[r["modes"][left] for r in rows];b=[r["modes"][right] for r in rows]
    ds=[int(x["success"])-int(y["success"]) for x,y in zip(a,b)]
    wins=ds.count(1);losses=ds.count(-1);d=wins+losses;n=len(ds)
    rng=random.Random(720317);boot=sorted(sum(rng.choices(ds,k=n))/n for _ in range(20000))
    return dict(n=n,wins=wins,losses=losses,both_success=sum(x["success"] and y["success"] for x,y in zip(a,b)),tie=n-d,delta=sum(ds)/n,
                ci95=[boot[499],boot[19499]],p=min(1.,2*sum(math.comb(d,i) for i in range(min(wins,losses)+1))/2**d),
                distinct_hints=sum(x["hints"]!=y["hints"] for x,y in zip(a,b)),distinct_code=sum(x["sha"]!=y["sha"] for x,y in zip(a,b)),
                file_wins=sum(x["pass_files"]>y["pass_files"] for x,y in zip(a,b)),file_losses=sum(x["pass_files"]<y["pass_files"] for x,y in zip(a,b)))


def grade(verify=False):
    verify_seal("decision-seal.json")
    labels=upstream("private");panel=read("panel.json.gz",LOCAL);decisions=read("calls.json.gz");assign=read("token-index.json.gz")
    rows=[];names=["original",*MODES]
    for q,c in panel.items():
        labels_q=labels[q];private=labels_q["selected"]; public=[(i,x["x"],x["y"]) for i,x in enumerate(c["samples"])]
        rawpub=c["public_files"]["input"];pubhash={digest(x) for x in rawpub}
        rec=dict(id=q,selected=[dict(index=i,x=digest(x),y=digest(y),duplicate_public=digest(x) in pubhash) for i,x,y in private],
                 eligible=labels_q["eligible"],total=labels_q["total"],modes={})
        codes={"original":(c["source"],"original")};cache={}
        for m in MODES:
            h=assign[q]["assignment"][m]["call"]; codes[m]=patch(c["source"],decisions[q][h]["text"])
        for m in names:
            src,why=codes[m]
            if src not in cache:cache[src]=execute(src,private),execute(src,public)
            test,pub=cache[src]
            rec["modes"][m]=dict(status=why,sha=digest(src) if src else None,private=test,pass_files=test.count("pass"),
                                 success=bool(test) and all(t=="pass" for t in test),public=pub,
                                 hints=assign[q]["assignment"][m]["hints"] if m in MODES else [])
        refs={clean(s) for s in labels_q["python3"]}; eligible=[s for s in refs if s and len(s)<=3000 and len(s.splitlines())<=90 and validate(s)]
        ref=min(eligible,key=lambda s:digest("R72/calibration/"+q+"/"+s)) if eligible else None
        check=execute(ref,private) if ref else []
        rec["reference"]=dict(sha=digest(ref) if ref else None,eligible=len(eligible),private=check)
        rows.append(rec)
        print(q,len(private),[int(rec["modes"][m]["success"]) for m in names],flush=True)
    total=sum(len(r["selected"]) for r in rows)
    calls=[a for s in decisions.values() for a in s.values()]
    results=dict(tasks=len(rows),files=total,official_files=sum(r["total"] for r in rows),eligible_files=sum(r["eligible"] for r in rows),
                 no_eligible=sum(not r["selected"] for r in rows),duplicate_public=sum(x["duplicate_public"] for r in rows for x in r["selected"]),
                 receipts=len(calls),input_tokens=sum(x["n_input"] for x in calls),output_tokens=sum(x["n_output"] for x in calls),
                 seconds=round(sum(x["elapsed_s"] or 0 for x in calls),3),transport_errors=sum(bool(x["transport_errors"]) for x in calls),
                 public_cases=sum(len(c["samples"]) for c in panel.values()),reference_missing=sum(not r["reference"]["sha"] for r in rows),
                 reference_success=sum(bool(r["reference"]["private"]) and set(r["reference"]["private"])=={"pass"} for r in rows),
                 reference_pass_files=sum(r["reference"]["private"].count("pass") for r in rows),
                 reference_tested_files=sum(len(r["reference"]["private"]) for r in rows),modes={},contrasts={})
    for m in names:
        a=[r["modes"][m] for r in rows]
        results["modes"][m]=dict(success=sum(x["success"] for x in a),pass_files=sum(x["pass_files"] for x in a),
            public_pass=sum(x["public"].count("pass") for x in a),public_success=sum(set(x["public"])=={"pass"} for x in a),
            patch_status=dict(Counter(x["status"] for x in a)),file_status=dict(Counter(v for x in a for v in x["private"])))
    for m in ("line","edge","plain"):results["contrasts"]["conditional_vs_"+m]=paired(rows,"conditional",m)
    write("per-task.json.gz",rows,verify=verify);write("results.json",results,verify=verify)
    print(results)


if __name__=="__main__":
    import sys
    grade("--verify" in sys.argv)
