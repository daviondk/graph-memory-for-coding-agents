"""Freeze the original stream operator outputs and the two maintained-index output digests."""
import argparse
from hashlib import sha256
import json
import sys

from prepare import EXP, HERE, ROSTER, load, save

STREAM=HERE.parent/"stream"
sys.path.insert(0,str(STREAM))
sys.path.insert(0,str(STREAM/"indexed"))
import study as original
import bench as indexed
from engine import session


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def output_digest(rows):
    return sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()


def cases():
    receipt=load(HERE/"source.json")
    assert digest(ROSTER)==receipt["roster_r71"]
    for fn,h in receipt["files"].items():
        assert digest(HERE/fn)==h,fn
    roster=load(HERE/"roster.json.gz")
    bank=load(HERE/"events.json.gz")
    assert bank.keys()=={u for u,r in roster.items() if r["status"]=="included"}
    entries={}
    for run in ("1","2"):
        for uid,record in sorted(roster.items()):
            if record["run"]!=run or uid not in bank:
                continue
            rows=bank[uid]
            assert [i for i,_ in rows]==sorted({i for i,_ in rows})
            events=[tuple(ps) for _,ps in rows]
            assert all(1<=len(p)<=20 and len(p)==len(set(p)) and all(type(x) is int and 0<=x<2**52 for x in p) for p in events)
            entries[run+"-"+uid]=(run,record["task"],events)
    return entries


def forecast(verify):
    data=cases()
    initial=original.forecast(data)
    hashes={path.relative_to(EXP).as_posix():digest(path) for path in
            (HERE/"source.json", HERE/"forecast.py", HERE/"PROTOCOL_RU.md", HERE/"INDEX_PROTOCOL_RU.md",
             STREAM/"engine.py", STREAM/"study.py", STREAM/"indexed"/"bench.py", STREAM/"indexed"/"indexes.py")}
    for uid,(_,_,events) in data.items():
        initial[uid]["index_digests"]={n:output_digest(session(indexed.PLANS[n],events)) for n in ("Bisect","IndexedHeap")}
    save(HERE/"forecasts.json.gz",dict(inputs=hashes,rows=initial),verify)
    print(len(data),"sessions sealed",digest(HERE/"forecasts.json.gz"))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    forecast(cli.parse_args().verify)
