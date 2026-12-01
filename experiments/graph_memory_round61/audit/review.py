"""Independent schedule, oracle and archived counter replay; no experiment aggregator imports."""
from collections import Counter, defaultdict, deque
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R61 = HERE.parent
EXP = R61.parent
SOURCES = {"r60":"graph_memory_round60/panel","r59":"graph_memory_round59/holdout",
           "replication":"graph_memory_round57/replication","seed_pair":"graph_memory_round57/seed_pair"}
PROTOCOLS = {"faults":"30d411b6efdbccc559850a8f8a27f3e62cd267b8cc2092ab8c505ea429356778",
             "transfer":"ce2f1f9f437419ff1ece957f798e5bcbccab8f2502970f3f28adc06bdcdb85cb"}
FIELDS = ["posting_bytes","body_bytes","posting_calls","body_calls","scan_bytes",
          "recovered0","recovered1","recovered2","failed","exact_hit"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


@lru_cache(maxsize=None)
def source(group):
    return read(EXP/SOURCES[group]/"events.json.gz")


@lru_cache(maxsize=None)
def sequence(group, repo, schedule):
    # Recreate query schedule directly from raw path strings; compute scores by
    # visiting actual co-change events, independently of the archived bitset oracle.
    items=source(group)[repo]
    total=sum(2<=len(paths)<=64 for _,paths in items)
    mid=total//2
    table={}
    history=[]
    postings=defaultdict(list)
    recent=deque(maxlen=32)
    oracle=hashlib.sha256()
    rows=[]
    for t,(sha1,paths) in enumerate(items):
        paths=paths if len(paths)<=64 else []
        k=int(sha1,16)
        query=(len(paths)>=2 and (t>=64 if schedule=="B" else t>=len(items)//2 and k%11==0))
        if query:
            anchor=table.get(paths[(k if schedule=="B" else k//11)%len(paths)],-1)
            freq=Counter(f for row in recent for f in row)
            scores=Counter(f for j in postings[anchor] for f in history[j])
            ranked=sorted((f for f in range(len(table)) if f!=anchor),key=lambda f:(-scores[f],-freq[f],f))
            ranks=[(f,scores[f]) for f in ranked[:8]]
            oracle.update(json.dumps([sha1,anchor,ranks],separators=(",",":")).encode()+b"\n")
            if len(history)>=mid:
                rows.append((t,sha1,len(history),anchor))
        members=tuple(table.setdefault(s,len(table)) for s in paths)
        recent.append(members)
        if len(members)>=2:
            for f in members:
                postings[f].append(len(history))
            history.append(members)
    return rows,oracle.hexdigest(),mid


def compare_pairs(logs, cap, which):
    out={}
    for mask in which:
        n=[0,0]
        for r in logs:
            for i,arm in enumerate(("count","hybrid")):
                n[i]+=sum(r["arms"][f"{cap}/{mask}/{arm}"][:2])
        out[mask]=dict(count=n[0],hybrid=n[1],delta_bytes=n[1]-n[0])
    return out


def main():
    report={"sources":{},"protocols":{},"cases":{},"primary":{}}
    for group,location in SOURCES.items():
        p=EXP/location/"events.json.gz"
        report["sources"][group]={"path":p.relative_to(EXP).as_posix(),"sha256":sha(p.read_bytes())}
    old=read(EXP/"graph_memory_round60/coverage/runs.json.gz")["cases"]
    succinct=read(EXP/"graph_memory_round60/succinct/runs.json.gz")
    for branch in ("faults","transfer"):
        protocol=sha((R61/branch/"PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n"))
        archive=R61/branch/"runs.json.gz"
        raw=read(archive)
        assert PROTOCOLS[branch]==protocol==raw["protocol"] and raw["fields"]==FIELDS
        if branch=="faults":
            assert raw["source_sha256"]=={k:report["sources"][k]["sha256"] for k in ("r59","r60")}
        report["protocols"][branch]={"sha256_lf":protocol,"raw_sha256":sha(archive.read_bytes())}
        for key,c in raw["cases"].items():
            if branch=="faults":
                group,layout,repo=key.split("/",2)
            else:
                group,repo=key.split("/",1)
                layout="B"
            group="r60" if group=="calibration" else group
            rows,h,cut=sequence(group,repo,layout)
            assert c.get("head",c.get("git_head"))==source(group)[repo][-1][0]
            assert c["oracle"]==h and c.get("fence",cut)==cut
            assert rows==[(x["t"],x["sha"],x["prefix"],x["anchor"]) for x in c["logs"]]
            controls=0
            if branch=="faults":
                legacy=old[("new" if group=="r60" else group)+"/"+layout+"/"+repo]
                assert legacy["oracle"]==h and len(legacy["logs"])==len(rows)
                for src,dst in zip(legacy["logs"],c["logs"],strict=True):
                    for cap in (1024,4096):
                        for archived,new in (("exact","exact"),("xor","xor"),("notify","clean/count")):
                            blob=src["arms"][f"{cap}/{archived}"]
                            assert [blob.get(f,0) for f in FIELDS[:5]]==dst["arms"][f"{cap}/{new}"][:5]
                            controls+=1
                if layout=="B":
                    pairs=compare_pairs(c["logs"],1024,["half"])
                    report["primary"].setdefault("faults/"+group,{})[repo]=pairs
            elif group=="r60":
                legacy=succinct["new/B/"+repo]
                for cap in (1024,4096):
                    for archived,new in (("exact","exact"),("notify","clean/count")):
                        x=legacy[f"{cap}/{archived}/best"]["queries"]
                        assert x==[r["arms"][f"{cap}/{new}"][:4] for r in c["logs"]]
                        controls+=len(x)
            else:
                pairs=compare_pairs(c["logs"],1024,list(map(str,range(5))))
                report["primary"].setdefault("transfer/"+group,{})[repo]=pairs
            report["cases"][branch+"/"+key]=dict(queries=len(rows),causal_oracle=h,archived_control_rows=controls)
    strong=read(R61/"transfer/runs.json.gz")["cases"]
    report["transfer_xor_control"]={}
    for group in ("replication","seed_pair"):
        rows=[r for k,c in strong.items() if k.startswith(group+"/") for r in c["logs"]]
        baseline=sum(sum(r["arms"]["1024/xor"][:2]) for r in rows)
        hybrid=[sum(sum(r["arms"][f"1024/{s}/hybrid"][:2]) for r in rows) for s in range(5)]
        report["transfer_xor_control"][group]={"xor":baseline,"hybrid":hybrid,
                                                "hybrid_minus_xor":[v-baseline for v in hybrid]}
    totals={}
    for k,data in report["primary"].items():
        sums=defaultdict(Counter)
        for sub in data.values():
            for seed,values in sub.items():sums[seed].update(values)
        totals[k]={s:dict(x) for s,x in sums.items()}
    report["panel_totals"]=totals
    encoded=(json.dumps(report,indent=2,sort_keys=True)+"\n").encode()
    if "--verify" in sys.argv:
        assert json.loads((HERE/"independent.json").read_bytes())==report
    else:
        (HERE/"independent.json").write_bytes(encoded)
    print(json.dumps(totals,sort_keys=True),"archived controls",sum(v["archived_control_rows"] for v in report["cases"].values()))


if __name__=="__main__":
    main()
