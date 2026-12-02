"""Select a real incorrect submission and summarize spectra using only released public executions."""
import io
import math
import re
import tokenize
from collections import Counter
import safe_runner
from util72 import IDS, LOCAL, digest, normalized, upstream, write


def clean(raw):
    lines=raw.replace("\r\n","\n").replace("\r","\n").splitlines()
    try:
        for t in tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline):
            if t.type==tokenize.COMMENT:
                i,col=t.start
                lines[i-1]=lines[i-1][:col]
    except (ValueError,IndentationError,tokenize.TokenError):
        return ""
    return "\n".join(line.rstrip() for line in lines).rstrip()+"\n"


def samples(test):
    if len(test["input"])!=1 or len(test["output"])!=1:return []
    lines=test["input"][0].strip().splitlines();outs=test["output"][0].strip().splitlines()
    try:t=int(lines[0])
    except (ValueError,IndexError):return []
    if t<2 or len(outs)!=t or (len(lines)-1)%t or any(len(x.split())!=1 for x in outs):return []
    k=(len(lines)-1)//t
    if not 1<=k<=3:return []
    return [dict(x="1\n"+"\n".join(lines[1+i*k:1+(i+1)*k])+"\n",y=outs[i].strip()) for i in range(min(t,8))]


def ranks(obs):
    f=sum(not x["pass"] for x in obs)
    counts={}
    for k in ("lines","edges"):
        slots=[]
        for passed in (False,True):
            c=Counter()
            for row in obs:
                if row["pass"]==passed:
                    c.update(tuple(x) if k=="edges" else x for x in row[k])
            slots.append(c)
        counts[k]=slots
    fl,pl=counts["lines"]; fe,pe=counts["edges"]
    line={s:v/math.sqrt(f*(v+pl[s])) for s,v in fl.items()}
    edge={s:0. for s in fl}; cond=edge.copy()
    for (s,t),v in fe.items():
        w=pe[s,t]
        edge[s]=max(edge[s],v/math.sqrt(f*(v+w)))
        if pl[s]:
            cond[s]=max(cond[s],(v+.5)/(fl[s]+1)-(w+.5)/(pl[s]+1))
    return dict(plain=[],**{m:sorted(line,key=lambda s:(-score[s],-line[s],s))[:3] for m,score in (("line",line),("edge",edge),("conditional",cond))})


def make():
    data=upstream("public");assert set(data)==IDS
    LOCAL.mkdir(exist_ok=True)
    logs={};panel={};receipts={}
    for key in sorted(IDS):
        row=data[key];st=samples(row["public_tests"])
        log=logs[key]=dict(submissions=len(row["python3"]),public_cases=len(st),examined=[])
        if not st:log["excluded"]="public_format";continue
        cand={}
        for i,raw in enumerate(row["python3"]):
            s=clean(raw)
            if s and len(s)<=1800 and len(s.splitlines())<=54 and s not in cand and safe_runner.validate(s):cand[s]=i
        log["eligible_programs"]=len(cand)
        for s in sorted(cand,key=lambda s:digest("R72/bug/"+key+"/"+s))[:20]:
            r=safe_runner.sandbox(s,[v["x"] for v in st],trace=True)
            out=r["rows"];log["examined"].append(dict(index=cand[s],status=r["status"],row_status=[x["status"] for x in out]))
            if len(out)!=len(st) or any(v["status"]!="ok" for v in out):continue
            obs=[{"pass":normalized(a["out"])==normalized(b["y"]),"lines":a["lines"],"edges":a["edges"],"input_sha":digest(b["x"]),"actual_sha":digest(a["out"]),"expected_sha":digest(b["y"])} for a,b in zip(out,st)]
            passed=[x["pass"] for x in obs]
            if all(passed) or not any(passed):continue
            rank=ranks(obs)
            rec=receipts[key]=dict(source_sha=digest(s),source_index=cand[s],selected=rank,observations=obs)
            desc=re.split(r"(?im)^\s*examples?\s*$",row["description"],maxsplit=1)[0].strip()[:2700]
            evidence=[dict(st[i],actual=out[i]["out"][:220]) for i in [passed.index(False),passed.index(True)]]
            panel[key]=dict(source=s,description=desc,evidence=evidence,samples=st,public_files=row["public_tests"],selected=rank)
            log["source_index"]=cand[s]
            break
        if key not in panel:log["excluded"]="no_mixed_candidate"
        print(key, len(log["examined"]),log.get("excluded","selected"),flush=True)
    write("panel.json.gz",panel,LOCAL);write("observations.json.gz",receipts)
    write("roster.json",dict(selected=sorted(panel),ledger=logs,total=len(IDS)))
    print("Selected",len(panel),flush=True)


if __name__=="__main__":make()
