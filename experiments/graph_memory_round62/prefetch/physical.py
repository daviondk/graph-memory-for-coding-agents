"""Independently serve original Git bytes from a scratch SQLite database on D:."""
import argparse
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha1,sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from shared import HERE,read,dump,get
from bind import CACHE
from replay import CAPS,POLICIES


def body(pair):
    key,meta=pair
    old=CACHE/"base"/sha256(meta["uri"].encode()).hexdigest()
    data=old.read_bytes() if old.is_file() else get(meta["uri"])
    assert len(data)==meta["size"] and sha256(data).hexdigest()==meta["sha256"]
    assert sha1(f"blob {len(data)}\0".encode()+data).hexdigest()==meta["oid"]
    return meta["oid"],data


def build_db(db,metadata):
    db.execute("create table objects(oid text primary key, body blob not null) without rowid")
    available=[(k,v) for k,v in sorted(metadata.items()) if v["status"]=="present"]
    with ThreadPoolExecutor(max_workers=8) as pool, db:
        for oid,data in pool.map(body,available):
            db.execute("insert or ignore into objects values (?,?)",(oid,data))
    count,size=db.execute("select count(*),sum(length(body)) from objects").fetchone()
    return dict(objects=count,logical_store_bytes=size,sqlite=sqlite3.sqlite_version)


def serve(db,seq,metadata,policy,cap):
    store=OrderedDict()
    pending=set()
    used=0
    current=None
    totals=Counter(demand_calls=0,spec_calls=0,demand_bytes=0,spec_bytes=0)
    events=seq["events"]
    def blob(i): return metadata[seq["address"][str(i)]]
    def obtain(m,src):
        nonlocal used
        ins=db.execute("select body from objects where oid=?",(m["oid"],)).fetchone()
        data=ins[0]
        n=len(data)
        assert n==m["size"]
        totals[src+"_calls"]+=1
        totals[src+"_bytes"]+=n
        if n>cap:return
        while used+n>cap:
            victim,b=store.popitem(last=False)
            used-=len(b)
            pending.discard(victim)
        store[m["oid"]]=data
        used+=len(data)
    for i,ev in enumerate(events):
        is_window=ev[0] in ("open","window")
        wanted=blob(ev[1]) if is_window else {}
        if policy!="singleton_keep":
            for old in list(pending-{wanted.get("oid")}):
                pending.remove(old)
                used-=len(store.pop(old))
        if is_window:
            current=ev[1]
            if wanted["status"]!="present":continue
            key=wanted["oid"]
            if key in store:
                store.move_to_end(key)
                pending.discard(key)
            else:obtain(wanted,"demand")
        elif ev[0] in ("find_file","search_dir") and policy!="demand":
            options=[p for p in ev[1] if p!=current]
            if not options or (len(options)>1 and policy not in ("first","last")):continue
            choice=blob(options[-1] if policy=="last" else options[0])
            if choice["status"]!="present" or choice["size"]>cap or choice["oid"] in store:continue
            if policy=="oracle_singleton":
                nxt=events[i+1] if i+1<len(events) else ["end"]
                if nxt[0] not in ("open","window") or blob(nxt[1]).get("oid")!=choice["oid"]: continue
            if policy=="singleton_noevict" and used+choice["size"]>cap:continue
            obtain(choice,"spec")
            pending.add(choice["oid"])
        assert sum(len(v) for v in store.values())==used<=cap
    return totals


def run():
    metadata=read(HERE/"bindings.json.gz")
    streams=read(HERE/"streams.json.gz")
    logs=read(HERE/"read-log.json.gz")
    aggregate={}
    checks=0
    with TemporaryDirectory(dir=HERE,prefix="io-audit-") as tmp, closing(sqlite3.connect(Path(tmp)/"source.sqlite")) as db:
        settings=build_db(db,metadata)
        settings["file_bytes"]=(Path(tmp)/"source.sqlite").stat().st_size
        for cap in CAPS:
            for policy in POLICIES:
                tally=Counter()
                for s,sim in zip(streams,logs[str(cap)][policy],strict=True):
                    measured=serve(db,s,metadata,policy,cap)
                    expected=sim["metrics"]
                    for key,logical in (("demand_calls","demand_misses"),("spec_calls","spec_reads"),("demand_bytes","demand_bytes"),("spec_bytes","spec_bytes")):
                        assert measured[key]==expected.get(logical,0),(s["issue"],s["actor"],policy,key)
                    tally.update(measured)
                    checks+=1
                aggregate[f"{cap}/{policy}"]=dict(tally)
    return dict(physical_source=settings,checked_sessions_arms=checks,by_budget_arm=aggregate)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    res=run()
    if args.verify: assert read(HERE/"physical.json")==res
    else:dump("physical.json",res)
    print("Physical I/O matched",res["checked_sessions_arms"],"session-arm configurations")
