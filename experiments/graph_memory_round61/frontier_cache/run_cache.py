"""Paired, real loopback TCP replays of the exact cache and full-map controls."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing, nullcontext
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import gzip
import json
import platform
import sqlite3

from certificates import Client, METHODS
import frontier_rpc
from frontier_rpc import R60, endpoint
from run_wire import BlockStore, prepare, load
from lazy_reader import Cache

HERE = Path(__file__).resolve().parent
PROTO = "f8ccb5ac151584b22b5e84384cd46bbdf153287d4916f3a1dde0ac5e44a21b6c"


def play(path, stream, cap, method, reference):
    ops, oracle = prepare(stream, "B")
    fence = sum(op[0]=="w" for op in ops)//2
    records = []
    ledger_digest = sha256()
    cache = Client(cap, method) if method != "stateless" else None
    # The full-map service differs only in the positive-score cutoff. Same frame schema.
    cutoff = patch.object(frontier_rpc,"K",2**63) if method == "full_map" else nullcontext()
    with closing(BlockStore(path,"filelist",True)) as db:
        pos = 0
        while db.next_id < fence:
            op = ops[pos]
            pos += 1
            if op[0] == "w":
                assert db.append(*op[1:])
        assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0,0,0)
        with cutoff, endpoint(path) as (fetch, ledger, source):
            for op in ops[pos:]:
                if op[0] == "w":
                    assert db.append(*op[1:])
                    if cache is not None:
                        cache.update(op[3])
                    continue
                _, f, tie, prior, expected = op
                if cache is None:
                    rank, req, reply, _ = fetch(f,tie,prior)
                    reason = "stateless"
                else:
                    rank, reason, req, reply = cache.query(f,tie,prior,fetch)
                assert rank == expected
                ledger_digest.update((json.dumps(rank,separators=(",",":"))+"\n").encode())
                if reference is not None:
                    other = reference["rows"][len(records)]
                    assert other["anchor"] == f and other["prefix"] == db.next_id and other["rank"] == [list(v) for v in rank]
                    if req and method != "full_map":
                        assert req.hex() == other["request"] and reply.hex() == other["response"]
                usage = cache.cache.size if cache is not None else 0
                assert usage <= cap
                records.append(dict(anchor=f, prefix=db.next_id, reason=reason, req=req.hex(), reply=reply.hex(), resident=usage))
        tx, rx, sums = ledger.seal()
        it = iter(source)
        for row in records:
            if row["req"]:
                row["sql"] = next(it)
        assert next(it,None) is None
        assert sums["req"] + sums["reply"] == sum((len(r["req"])+len(r["reply"]))//2 for r in records)
        if reference is not None:
            assert ledger_digest.hexdigest() == reference["rank_sha"] and len(records) == len(reference["rows"])
    return dict(records=records, rank_sha=ledger_digest.hexdigest(), oracle=oracle, tx_sha=tx, rx_sha=rx,
                counters=dict(cache.work) if cache else {}, peak=cache.cache.peak if cache else 0)


def totals(raw):
    out = {}
    for key, case in raw["cases"].items():
        panel, cap, method, repo = key.split("/",3)
        dest = out.setdefault(panel+"/"+cap+"/"+method,dict(projects={},totals=Counter()))
        c = Counter()
        for row in case["records"]:
            c["queries"] += 1
            c[row["reason"]] += 1
            c["request"] += len(row["req"])//2
            c["reply"] += len(row["reply"])//2
            c["calls"] += bool(row["req"])
            s = row.get("sql",{})
            c["sql_bytes"] += s.get("posting_bytes",0)+s.get("body_bytes",0)
            c["sql_calls"] += s.get("posting_calls",0)+s.get("body_calls",0)
        c["wire"] = c["request"] + c["reply"]
        c.update(case["counters"])
        dest["projects"][repo] = dict(c,peak=case["peak"])
        dest["totals"].update(c)
    return out


def main():
    parser=ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    src = {"r60":R60/"panel/events.json.gz", "r59":R60.parent/"graph_memory_round59/holdout/events.json.gz"}
    hashes={g:sha256(p.read_bytes()).hexdigest() for g,p in src.items()}
    fp=HERE/"frames.json.gz"
    if args.verify:
        raw = load(fp)
        assert raw["protocol"] == PROTO and raw["sources"] == hashes and len(raw["cases"])==132
        assert totals(raw) == load(HERE/"results.json")
        print("verified",len(raw["cases"]),"physical replays")
        return
    ref = load(HERE.parent/"frontier/frames.json.gz")
    raw = dict(protocol=PROTO,sources=hashes,sqlite=sqlite3.sqlite_version,python=platform.python_version(),cases={})
    with TemporaryDirectory(dir=HERE) as tmp:
        path=Path(tmp)/"source.sqlite"
        for panel, source in src.items():
            for repo,stream in load(source).items():
                modes = [(0,"stateless")]+[(cap,m) for cap in (1024,4096) for m in METHODS]
                for cap,method in modes:
                    key=f"{panel}/{cap}/{method}/{repo}"
                    raw["cases"][key] = play(path,stream,cap,method,ref[repo] if panel=="r60" else None)
                    path.unlink()
            print(panel, "complete",flush=True)
    fp.write_bytes(gzip.compress(json.dumps(raw,sort_keys=True,separators=(",",":")).encode(),mtime=0))
    (HERE/"results.json").write_text(json.dumps(totals(raw),sort_keys=True,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
