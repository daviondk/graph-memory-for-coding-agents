"""Freeze the training-selected omitted positions and routes on six held-out workloads."""
import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
PROV=HERE.parent/"provenance"
sys.path.insert(0,str(PROV))
import evaluate as provenance
import routing as rt

ARMS=("Xor","TrainedLiteral","LastLiteral","Fused","FullRaw")
BUDGETS=("fixed4","adaptive")
PANELS=("CursorRead1","CursorRead2","Claude3","Claude4","Cursor1","Cursor2")
OPS=("local","ordinal","missing","membership","fused","singleton")
KINDS=("empty","raw","xor","literal","fused","single")
MASK=(1<<52)-1
MULT=0x9e3779b97f4a7
OFFSET=0x243f6a8885a31


def require(test, why):
    if not test:
        raise ValueError(why)


def get(name):
    b=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(b) if name.endswith(".gz") else b)


def put(name,obj,verify):
    raw=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    data=gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw
    p=HERE/name
    if verify:
        require(p.read_bytes()==data,name)
    else:
        with p.open("xb") as f:
            f.write(data)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def sources():
    base=HERE.parent.parent
    paths=[base/"graph_memory_round71"/d/n for d in ("next_read_external","next_read_replication")
           for n in ("episodes.json.gz","source.json")]
    paths += [base/"graph_memory_round82"/"replication"/n for n in ("events.json.gz","roster.json.gz","source.json")]
    paths += [HERE.parent/"behavior"/n for n in ("inputs.json.gz","targets.json.gz","roster.json.gz","seal.json")]
    paths += [PROV/n for n in ("cursor_reads.py","evaluate.py","routing.py")]
    return {p.relative_to(base).as_posix():digest(p) for p in paths}


def mapped(panel,x):
    require(type(x) is int and 0<=x<=MASK,"52-bit address")
    return ((MULT*x+OFFSET)&MASK) if panel.startswith("CursorRead") else x


def train():
    counts=defaultdict(Counter)
    projects,tasks=set(),set()
    nsrc=nquery=0
    for sid,task,project,records in rt.sessions("Claude3",True):
        projects.add(project)
        tasks.add(task)
        for rec in records:
            nsrc+=1
            positions={x:j for j,x in enumerate(rec.paths)}
            for _,q in rec.queries:
                nquery+=1
                if q in positions:
                    counts[len(rec.paths)][positions[q]]+=1
    chosen={str(d):max(range(d),key=lambda j:(ctr[j],j)) for d,ctr in counts.items()}
    return dict(omitted=chosen,counts={str(d):dict(ct) for d,ct in counts.items()},
                projects=sorted(projects),tasks=len(tasks),sources=nsrc,requests=nquery)


def kind(budget,arm,d):
    if d==0: return "empty"
    if arm=="Fused": return "fused"
    if arm=="FullRaw": return "raw"
    if budget=="fixed4":
        if d<=4: return "raw"
        if d>5: return "fused"
    if d==1: return "single"
    return "xor" if arm=="Xor" else "literal"


def omit(arm,d,trained):
    return trained["omitted"].get(str(d),d-1) if arm=="TrainedLiteral" else d-1


def predict(k,paths,q,omitted):
    d=len(paths)
    positive=q in paths
    if k in ("empty","raw"):
        return "local",-1,0
    if k=="fused":
        return "fused",int(positive),(52*d+7)//8 if positive else 0
    if k=="single":
        return "singleton",int(positive),0
    if k=="xor":
        return "ordinal",int(positive),((d-1).bit_length()+7)//8 if positive else 0
    if q!=paths[omitted] and positive:
        return "missing",1,7
    return "membership",int(positive),0


def forecast(verify):
    training=train()
    put("training.json",training,verify)
    bank={}
    for panel in PANELS:
        for sid,task,proj,records in provenance.panel_sessions(panel):
            require(proj not in training["projects"] and not rt.training_project(proj),"project holdout")
            out=[]
            for record in records:
                paths=tuple(mapped(panel,x) for x in record.paths)
                require(len(set(paths))==len(paths),"distinct projected paths")
                calls=[]
                for seq,target in record.queries:
                    q=mapped(panel,target)
                    pred=[]
                    for budget in BUDGETS:
                        for arm in ARMS:
                            k=kind(budget,arm,len(paths))
                            op,status,nb=predict(k,paths,q,omit(arm,len(paths),training))
                            pred.append([OPS.index(op),status,nb])
                    calls.append([seq,pred])
                out.append([len(paths),calls])
            bank[panel+"/"+sid]=[task,proj,out]
    put("forecasts.json.gz",bank,verify)
    files=("PROTOCOL.md","forecast.py","training.json","forecasts.json.gz")
    put("seal.json",dict(files={n:digest(HERE/n) for n in files},sources=sources(),
                         arms=ARMS,budgets=BUDGETS,operations=OPS),verify)
    print("Frozen",len(bank),"panel-sessions across",len(PANELS),"panels")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    forecast(cli.parse_args().verify)

