"""Use only issue identity, task order, base date and three independent archived file localizations."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha1,sha256
import gzip
import json
from pathlib import Path
import re
from urllib.request import Request,urlopen

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
CAL=EXP/"graph_memory_round78/abstain/architecture/order/calendar.json"
INPUT=EXP/"graph_memory_round79/feedback/strong/inputs.json.gz"
REV="c8cc9656d328f47e357648dca877c427ece467f2"
URL="https://raw.githubusercontent.com/simkimsia/capstone-mem-artifacts/"+REV+"/manifests/"
SOURCES={
    "openlibrary":("ol23","20260627",(1,),9501,"eda5645c707a17557f10a9a463b892bdd65add24","dd2c2a4fe150cc779220680edabb8c1dded660f1a46e383660ed369c46b8411c"),
    "qutebrowser":("qb23","20260618",(2,3),25584,"be2d85691ead6a92705ef77f2ca2084b858631b2","e154951fdea1ffefade68286b9afa6ea5fb3019720c9d093044bc974111e601d"),
}
ARMS=("Link","Hash","Strength","Late","AlwaysON","AlwaysOFF","LastDonor","Lag2")

def h(b):
    return sha256(b if isinstance(b,bytes) else b.encode()).hexdigest()

def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)

def save(name,v,verify):
    p=HERE/name
    data=(json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        old=p.read_bytes()
        assert (gzip.decompress(old) if p.suffix==".gz" else old)==data,name
    else:
        with p.open("xb") as f:
            f.write(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)

def whitelist():
    rows=read(CAL)["rows"]
    allowed={r["id"]:r["repo"].split("/")[-1] for r in rows}
    assert len(allowed)==29 and set(allowed.values())==set(SOURCES)
    return allowed

def upstream(repo):
    slug,date,reps,n,blob,digest=SOURCES[repo]
    with urlopen(Request(URL+f"MANIFEST-{slug}.md",headers={"User-Agent":"R81-benchmark-source-check"}),timeout=30) as f:
        data=f.read(n+1)
    assert len(data)==n and h(data)==digest and sha1(b"blob "+str(n).encode()+b"\x00"+data).hexdigest()==blob
    body=data.decode("utf8")
    for tag in ("4dd523f","kimsia-mem-agent:latest","kimi-k2-instruct-0905","ET2","base_commit_date"):
        assert tag in body,tag
    return body.splitlines()

def records(repo,with_outcomes):
    allow=whitelist()
    slug,date,reps,*_=SOURCES[repo]
    sections={(f"kimi_{slug}_{field}_et2_rep{rep}_{date}",arm):(rep,arm)
              for rep in reps for field,arm in (("mem","ON"),("nomem","OFF"))}
    blocks=defaultdict(list)
    label=None
    for line in upstream(repo):
        if line.startswith("### "):
            m=re.fullmatch(r"### `([^`]+)` \(mem-(ON|OFF)\)",line)
            label=sections.get(m.groups()) if m else None
            continue
        if label is None or not line.startswith("|"):
            continue
        fields=[s.strip().strip("`") for s in line.strip("|").split("|")]
        if len(fields)!=5 or not fields[0].isdigit():
            continue
        index,iid,when=fields[:3]
        if allow.get(iid)!=repo:
            continue
        item=dict(id=h(iid)[:20],idx=int(index),date=when)
        if with_outcomes:
            item["verdict"]=fields[3]
        blocks[label].append(item)
    assert set(blocks)==set(sections.values())
    return blocks

def project_metadata():
    output={}
    for repo in SOURCES:
        sections=records(repo,False)
        rows=next(iter(sections.values()))
        assert all(seq==rows for seq in sections.values()) and len(rows)==len({r["id"] for r in rows})
        assert len(rows)==(13 if repo=="openlibrary" else 12)
        assert [r["idx"] for r in rows]==sorted({r["idx"] for r in rows})
        assert [r["date"] for r in rows]==sorted(r["date"] for r in rows)
        slug,_,reps,_,blob,digest=SOURCES[repo]
        output[repo]=dict(rows=rows,replicates=list(reps),url=URL+f"MANIFEST-{slug}.md",sha256=digest,git_blob_sha1=blob)
    return output

def forecast(metadata):
    allow=whitelist()
    votes=defaultdict(Counter)
    keys=set()
    for a in read(INPUT):
        if a["method"]!="codex":
            continue
        iid=a["id"]
        assert iid in allow and (iid,a["run"]) not in keys
        keys.add((iid,a["run"]))
        votes[h(iid)[:20]].update(h(p)[:20] for p in set(a["files"]))
    assert keys=={(iid,rep) for iid in allow for rep in (1,2,3)}
    original={h(i)[:20]:i for i in allow}
    result=[]
    for repo,meta in metadata.items():
        rows=[]
        for item in meta["rows"]:
            uid=item["id"]
            fixed=sorted(k for k,n in votes[uid].items() if n>=2)
            donors=[d for d in rows if d["idx"]<item["idx"] and d["date"]<item["date"]]
            overlap={d["id"]:sorted(set(d["paths"])&set(fixed)) for d in donors}
            match=[d for d in donors if overlap[d["id"]]]
            decisions=dict(Link=bool(match),AlwaysON=True,AlwaysOFF=False,
                           LastDonor=bool(donors and overlap[donors[-1]["id"]]),
                           Lag2=any(d["idx"]<item["idx"]-1 for d in match))
            rows.append(dict(**item,repo=repo,paths=fixed,donors=overlap,arms=decisions,
                    tie=h("810711|"+original[uid]),replicates=meta["replicates"]))
        k=sum(r["arms"]["Link"] for r in rows)
        for arm,key in (("Hash",lambda r:(r["tie"],)),("Strength",lambda r:(-len(r["paths"]),r["tie"])),
                        ("Late",lambda r:(-r["idx"],r["tie"]))):
            selected={r["id"] for r in sorted(rows,key=key)[:k]}
            for r in rows:
                r["arms"][arm]=r["id"] in selected
        result.extend(rows)
    return result

def run(verify,fetch):
    if fetch or not verify:
        save("metadata.json",project_metadata(),verify)
    pred=forecast(read(HERE/"metadata.json"))
    save("predictions.json.gz",pred,verify)
    src=(CAL,INPUT,HERE/"PROTOCOL_RU.md",HERE/"predict.py",HERE/"metadata.json",HERE/"predictions.json.gz")
    save("seal.json",{p.relative_to(EXP).as_posix():h(p.read_bytes()) for p in src},verify)
    print("Paired tasks",len(pred),"ON slots",{r:sum(t["arms"]["Link"] for t in pred if t["repo"]==r) for r in SOURCES})

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true",help="also recheck the two immutable metadata projections")
    a=cli.parse_args()
    run(a.verify,a.upstream)
