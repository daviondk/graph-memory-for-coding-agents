"""Paired physical SQLite/TCP replay and out-of-repository selection of fixed width."""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from adaptive import ARMS,HERE,R61,W,BlockStore,Client,endpoint,prepare

EXP=R61.parent
PANELS={"r60":"graph_memory_round60/panel","r59":"graph_memory_round59/holdout",
        "replication":"graph_memory_round57/replication","seed_pair":"graph_memory_round57/seed_pair"}
CAPS=(1024,4096)
HASH="aecc1abbb1a7edc0adf385794fac6f13a686987d7ab3b308e8ae5c7ff4414603"
FIELDS=("prefix","anchor","reason","width","signal","resident_before","record_charge","previous_width",
        "request_hex","response_hex","resident_after","posting_bytes","body_bytes","posting_calls","body_calls")


def load(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def save(path,data):
    if path.suffix==".gz":
        body=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
        path.write_bytes(gzip.compress(body,mtime=0))
    else:
        path.write_text(json.dumps(data,sort_keys=True,indent=2)+"\n",encoding="utf-8")


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def play(path,ops,cap,mode):
    client=Client(cap,mode)
    log=[]
    h=hashlib.sha256()
    with closing(BlockStore(path,"filelist")) as db,endpoint(path) as (fetch,work,ledger):
        for op in ops:
            if op[0]=="w":
                assert db.append(*op[1:])
                client.update(op[3])
            else:
                _,f,tie,prior,gold=op
                ranked,data=client.query(f,tie,prior,fetch)
                assert gold==ranked and client.cache.size<=cap
                h.update((json.dumps(ranked,separators=(",",":"))+"\n").encode())
                log.append([db.next_id,f,*data,client.cache.size])
    it=iter(work)
    for r in log:
        v=next(it) if r[8] else {}
        r.extend([v.get(x,0) for x in FIELDS[-4:]])
    assert next(it,None) is None
    tx,rx,counts=ledger.seal()
    assert counts.get("req",0)+counts.get("reply",0)==sum(price(r) for r in log)
    return dict(rows=log,tx=tx,rx=rx,ranks=h.hexdigest(),peak=client.cache.peak)


def price(row):
    return (len(row[8])+len(row[9]))//2


def get_cost(rows):
    return sum(map(price,rows))


def project(path,repo,items):
    tmp=Path(path)
    base=tmp/"middle.sqlite"
    current=tmp/"source.sqlite"
    ops,digest=prepare(items,"B")
    fence=sum(o[0]=="w" for o in ops)//2
    try:
        i=0
        with closing(BlockStore(base,"filelist",True)) as db:
            while db.next_id<fence:
                if ops[i][0]=="w":
                    assert db.append(*ops[i][1:])
                i+=1
            assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
        cases={}
        for cap in CAPS:
            for mode in ARMS:
                shutil.copyfile(base,current)
                key=f"{cap}/{mode}/{repo}"
                cases[key]=play(current,ops[i:],cap,mode)
                cases[key]["oracle"]=digest
                current.unlink()
        return cases
    finally:
        if base.exists():
            base.unlink()


def verify_trace(raw):
    for key,c in raw["cases"].items():
        panel,cap,arm,repo=key.split("/",3)
        cap=int(cap)
        tx,rx=hashlib.sha256(),hashlib.sha256()
        for row in c["rows"]:
            q=row[8]
            if not q:
                assert row[2].startswith("local") and row[3]==0 and not row[9]
                continue
            assert int(q[-2:],16)==row[3] and bytes.fromhex(q)[4]==5
            old,charge,pre=row[7],row[6],row[5]
            if arm!="adaptive":
                assert row[3]==(8 if arm=="padded8" else int(arm[5:])) and row[4]=="fixed"
            elif not old:
                assert row[3]==8 and row[4]=="cold"
            elif charge>cap/4 or (pre>=7*cap/8 and charge>cap/8):
                assert row[3]==8 and row[4]=="pressure"
            else:
                assert row[3]==(12 if old==8 else 16) and row[4]==("hold" if old==16 else "grow")
            tx.update(bytes.fromhex(q))
            rx.update(bytes.fromhex(row[9]))
        assert (tx.hexdigest(),rx.hexdigest())==(c["tx"],c["rx"])


def check_r61(raw):
    old=load(R61/"frontier_buffer/frames.json.gz")["cases"]
    n=0
    for key,c in raw["cases"].items():
        g,cap,arm,repo=key.split("/",3)
        if g not in PANELS or not arm.startswith("fixed"):
            continue
        ref=old[f"{g}/{cap}/lexicographic/{arm[5:]}/{repo}"]
        assert c["ranks"]==ref["rank_sha"] and c["peak"]==ref["peak"]
        for r,v in zip(c["rows"],ref["rows"],strict=True):
            assert [r[0],r[1],r[2],r[9],r[10]]==[v[0],v[1],v[2],v[4],v[5]]
            assert len(r[8])==len(v[3])+2*bool(v[3])
            n+=1
    return n


def get_train(raw):
    train={}
    for key,c in raw["cases"].items():
        g,cap,arm,repo=key.split("/",3)
        if arm.startswith("fixed"):
            by_arm=train.setdefault(g+"/"+repo,{}).setdefault(cap,{})
            by_arm[arm]=get_cost(c["rows"])
    return train


def best_ref(pop,cap):
    assert pop
    return min((f"fixed{w}" for w in W),key=lambda arm:sum(p[str(cap)][arm] for p in pop))


def summary(raw,train,external):
    projects={}
    groups=defaultdict(Counter)
    for key,case in raw["cases"].items():
        g,cap,arm,repo=key.split("/",3)
        rows=case["rows"]
        pkey=g+"/"+repo
        stats=Counter()
        for r in rows:
            stats.update(queries=1,wire=price(r),calls=int(bool(r[8])),
                         sql_bytes=r[11]+r[12],sql_calls=r[13]+r[14])
            if r[8]:
                stats[f"requests_{r[3]}"]+=1
                stats[r[4]]+=1
        stats["peak"]=case["peak"]
        projects[key]=dict(stats)
        groups[f"{g}/{cap}/{arm}"].update({k:v for k,v in stats.items() if k!="peak"})
        if arm!="adaptive":
            continue
        # Always exclude homonyms even on an allegedly fresh external panel.
        others=[p for k,p in train.items() if k.split("/",1)[1]!=repo]
        by_panel=others if external else [p for k,p in train.items() if not k.startswith(g+"/") and k.split("/",1)[1]!=repo]
        choices={"repo_out":best_ref(others,cap),"panel_out":best_ref(by_panel,cap)}
        costs={f"fixed{w}":get_cost(raw["cases"][f"{g}/{cap}/fixed{w}/{repo}"]["rows"]) for w in W}
        choices["hindsight"]=min(costs,key=costs.get)
        for label,chosen in choices.items():
            ref=raw["cases"][f"{g}/{cap}/{chosen}/{repo}"]["rows"]
            detail=Counter()
            for r,b in zip(rows,ref,strict=True):
                assert r[:2]==b[:2]
                cat="both" if r[8] and b[8] else "added" if r[8] else "avoided" if b[8] else "neither"
                detail[cat+"_n"]+=1
                detail[cat+"_delta"]+=price(r)-price(b)
            diff=stats["wire"]-costs[chosen]
            assert diff==sum(detail.get(k+"_delta",0) for k in ("both","added","avoided"))
            detail.update(baseline=costs[chosen],adaptive=stats["wire"],delta=diff,
                          wins=int(diff<0),losses=int(diff>0),ties=int(diff==0),projects=1)
            projects[key][label]={"chosen":chosen,**detail}
            groups[f"{g}/{cap}/{label}"].update(detail)
    return dict(groups=dict(groups),projects=projects)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--external",type=Path)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    base=(args.out or HERE).resolve()
    if args.external and base==HERE:
        parser.error("--external requires a separate --out directory")
    base.mkdir(exist_ok=True,parents=True)
    inputs=({"external":args.external.resolve()} if args.external else
            {g:EXP/d/"events.json.gz" for g,d in PANELS.items()})
    assert hashlib.sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==HASH
    hashes={g:fingerprint(p) for g,p in inputs.items()}
    fp=base/"runs.json.gz"
    if not args.verify:
        raw=dict(protocol=HASH,sources=hashes,fields=FIELDS,python=platform.python_version(),
                 sqlite=sqlite3.sqlite_version,cases={})
        with TemporaryDirectory(dir=base) as tmp:
            for g,p in inputs.items():
                for repo,stream in load(p).items():
                    more=project(tmp,repo,stream)
                    raw["cases"].update({g+"/"+k:v for k,v in more.items()})
                    print(g,repo,len(raw["cases"]),flush=True)
        save(fp,raw)
    raw=load(fp)
    assert raw["protocol"]==HASH and raw["sources"]==hashes
    verify_trace(raw)
    if args.external:
        train=load(HERE/"training_widths.json")
    else:
        print("Fixed-control R61 checks:",check_r61(raw))
        train=get_train(raw)
        if args.verify:
            assert load(HERE/"training_widths.json")==train
        else:
            save(HERE/"training_widths.json",train)
    report=summary(raw,train,bool(args.external))
    if args.verify:
        assert load(base/"results.json")==report
    else:
        save(base/"results.json",report)
    for group in inputs:
        for cap in CAPS:
            d=report["groups"][f"{group}/{cap}/repo_out"]
            print(group,cap,d["adaptive"],d["baseline"],d["delta"])


if __name__=="__main__":
    main()
