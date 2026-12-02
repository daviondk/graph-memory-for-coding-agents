"""Independent secondary judge on the upstream generated_tests column after both prediction and plan seals."""
import json
import os
import subprocess
import sys
from util72 import ARROW,HERE,LOCAL,MODES,digest,read,verify_seal,write


def data():
    from release import get
    sha,rows=get(["name","generated_tests","solutions"])
    assert sha=="aa426cbdb202bf8703b658bcb31fd1878ca7cfd33ca07d3b703dc94ca6a2b651"
    panel=read("panel.json.gz",LOCAL);short={}
    for v in rows:
        id=v["name"].split(".")[0]
        if id not in panel:continue
        p=panel[id];exclude=set(p["public_files"]["input"])|{x["x"] for x in p["samples"]}
        suite=v["generated_tests"];eligible=[];known=set();xs=suite["input"];ys=suite["output"]
        for i,(x,y) in enumerate(zip(xs,ys,strict=True)):
            if len(x)>12000 or len(y)>3000 or len(y.splitlines())>256 or x in exclude or x in known:continue
            known.add(x);eligible.append((i,x,y))
        cases=sorted(eligible,key=lambda a:digest(f"R72/generated/{id}/{a[0]}"))[:16]
        subs=v["solutions"];short[id]=dict(cases=cases,total=len(xs),eligible=len(eligible),refs=[s for l,s in zip(subs["language"],subs["solution"]) if l==3])
    print(json.dumps(short,ensure_ascii=True))


def main(verify):
    from design72 import clean
    from grade72 import execute,patch,paired
    verify_seal("decision-seal.json")
    res=subprocess.run([str(ARROW),"-B",str(HERE/"generated72.py"),"extract"],check=True,stdout=subprocess.PIPE,env=dict(os.environ,PYTHONIOENCODING="utf8"))
    data=json.loads(res.stdout);panel=read("panel.json.gz",LOCAL);modes=("original",*MODES)
    private={r["id"]:r for r in read("per-task.json.gz")}; index=read("token-index.json.gz"); calls=read("calls.json.gz")
    ledger=[];summary={}
    for q,c in panel.items():
        v=data[q];samples=v["cases"];old=private[q];cache={}
        source={"original":c["source"]}; policy=index[q]["assignment"]
        for m in MODES:source[m]=patch(c["source"],calls[q][policy[m]["call"]]["text"])[0]
        ref_sha=old["reference"]["sha"];ref=next((x for x in (clean(s) for s in v["refs"]) if digest(x)==ref_sha),None);assert ref or not ref_sha
        r=dict(id=q,existing_private=bool(old["selected"]),generated_total=v["total"],generated_eligible=v["eligible"],samples=[(i,digest(x),digest(y)) for i,x,y in samples],modes={})
        for m,s in {**source,"reference":ref}.items():
            if s not in cache:cache[s]=execute(s,samples)
            scores=cache[s];before=old["reference"]["private"] if m=="reference" else old["modes"][m]["private"]
            all_tests=before+scores
            r["modes"][m]=dict(scores=scores,success=bool(scores) and set(scores)=={"pass"},
                               union_success=bool(all_tests) and set(all_tests)=={"pass"},pass_files=scores.count("pass"),
                               sha=digest(s) if s else None,hints=policy[m]["hints"] if m in MODES else [])
        ledger.append(r);print(q,len(samples),flush=True)
    for m in (*modes,"reference"):
        a=[r["modes"][m] for r in ledger]
        summary[m]=dict(generated=sum(g["success"] for g in a),union=sum(g["union_success"] for g in a),files=sum(g["pass_files"] for g in a),
                        previously_missing=sum(r["modes"][m]["success"] for r in ledger if not r["existing_private"]))
    result=dict(tasks=len(ledger),covered=sum(bool(r['samples']) for r in ledger),missing_private_covered=sum(bool(r['samples']) and not r['existing_private'] for r in ledger),
                total=sum(r["generated_total"] for r in ledger),eligible=sum(r["generated_eligible"] for r in ledger),files=sum(len(r["samples"]) for r in ledger),summary=summary,
                contrasts={m:paired(ledger,"conditional",m) for m in ("line","edge","plain")})
    write("generated-cases.json.gz",ledger,verify=verify);write("generated-results.json",result,verify=verify);print(result)


if __name__=="__main__":
    if "extract" in sys.argv:data()
    else:main("--verify" in sys.argv)
