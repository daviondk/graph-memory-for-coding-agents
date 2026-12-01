"""Paired TCP replay against the R60 exact server at the same live SQLite prefixes."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from frontier_rpc import R60, endpoint, rank_service
from run_wire import BlockStore, NEW_SHA, load, prepare, save

HERE = Path(__file__).resolve().parent
PROTOCOL = "471e36f8aa2206864cf34bb70cd3b23139b31cd3c795fe29b5ac1b391920cc33"
CONTROL = ("old_server", "notify_1k", "notify_4k")


def play(path, stream, repo, refs):
    ops, _ = prepare(stream, "B")
    fence = sum(o[0]=="w" for o in ops)//2
    old = refs[f"0/{repo}/0/server/0"]
    others = {m: refs[f"0/{repo}/{cap}/notify/0"]["reads"] for cap,m in ((1024, "notify_1k"), (4096,"notify_4k"))}
    with closing(BlockStore(path, "filelist", True)) as writer:
        pos = 0
        while writer.next_id < fence:
            op = ops[pos]
            pos += 1
            if op[0] == "w":
                assert writer.append(*op[1:])
        assert writer.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0,0,0)
        rows = []
        rank_hash = sha256()
        writes = 0
        with endpoint(path) as (new, ledger, source), rank_service(path, 0) as (baseline, baseline_ledger, _, baseline_sql):
            for op in ops[pos:]:
                if op[0] == "w":
                    assert writer.append(*op[1:])
                    writes += 1
                    continue
                _, f, tie, prior, expected = op
                rank,request,reply,mode = new(f,tie,prior)
                old_rank,(rq,rs,_) = baseline.rank(f,tie)
                assert rank == expected == old_rank
                rank_hash.update((json.dumps(rank,separators=(",",":"))+"\n").encode())
                i = len(rows)
                old_row = old["reads"][i]
                assert old_row[:2] == [writer.next_id,f] and old_row[3:6] == [rq,rs,1]
                controls = {"old_server":[rq,rs,1]}
                for name,log in others.items():
                    assert log[i][:2] == [writer.next_id,f]
                    controls[name] = log[i][3:6]
                rows.append(dict(prefix=writer.next_id, anchor=f, request=request.hex(), response=reply.hex(), mode=mode,
                                 rank=rank, controls=controls))
        tx,rx,tot = ledger.seal()
        before = baseline.ledger.seal()
        assert before == baseline_ledger.seal()
        assert before[:2] == (old["req_sha"],old["res_sha"])
        assert len(rows) == len(source) == len(old["reads"])
        assert rank_hash.hexdigest() == old["rank_sha"] and dict(baseline_sql) == old["sql"]
        for r,v in zip(rows,source):
            r["sql"] = v
        assert sum(len(bytes.fromhex(r["request"])) for r in rows) == tot["req"]
        return dict(rows=rows, tx=tx, rx=rx, reference_tx=before[0], reference_rx=before[1],
                    rank_sha=rank_hash.hexdigest(), writes=writes, old_sql=dict(baseline_sql))


def summarize(cases):
    stats = Counter()
    histogram = Counter()
    paired = {m: Counter() for m in CONTROL}
    for case in cases:
        stats.update(queries=len(case["rows"]), writes=case["writes"])
        for r in case["rows"]:
            q,a = len(bytes.fromhex(r["request"])),len(bytes.fromhex(r["response"]))
            stats.update(request=q,reply=a,wire=q+a)
            stats.update(r["sql"])
            size = r["sql"]["selected"]
            stats.update(tie_expanded=int(size>8), less_than_eight=int(size<8))
            stats[r["mode"]] += 1
            histogram[size] += 1
            for name,(rq,rs,calls) in r["controls"].items():
                paired[name].update(request=rq, reply=rs, wire=rq+rs, calls=calls)
                paired[name]["less" if q+a<rq+rs else "more" if q+a>rq+rs else "equal"] += 1
    old_sql = Counter()
    for c in cases:
        old_sql.update(c["old_sql"])
    assert old_sql["posting_bytes"]==stats["posting_bytes"] and old_sql["body_bytes"]==stats["body_bytes"]
    return dict(frontier=dict(stats), versus={k:dict(v) for k,v in paired.items()}, size_histogram=dict(sorted(histogram.items())))


def run():
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes()).hexdigest() == PROTOCOL
    src = R60/"panel/events.json.gz"
    assert sha256(src.read_bytes()).hexdigest() == NEW_SHA
    archives = R60/"wire/runs.json.gz"
    refs = load(archives)["runs"]
    cases = {}
    with TemporaryDirectory(dir=HERE) as folder:
        for index,(repo, stream) in enumerate(load(src).items()):
            cases[repo] = play(Path(folder) / f"case-{index}.sqlite", stream, repo, refs)
    summary = summarize(cases.values())
    assert summary["frontier"]["queries"]==485
    assert [summary["versus"][m]["wire"] for m in CONTROL] == [22511,16533,9146]
    return {"frames.json.gz": cases, "results.json": dict(total=summary, by_repo={k:summarize([v]) for k,v in cases.items()},
            source_sha256=NEW_SHA, comparison_runs_sha256=sha256(archives.read_bytes()).hexdigest(), protocol=PROTOCOL)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    outputs = run()
    for name,obj in outputs.items():
        if args.verify:
            assert json.loads(json.dumps(obj)) == load(HERE/name)
        else:
            save(HERE/name,obj)
    print(outputs["results.json"]["total"])
