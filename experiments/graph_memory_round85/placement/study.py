"""Cross-corpus comparison of source completion, exact result caching and full rows."""
import argparse
from collections import Counter
import gzip
import json
import sys

import numpy as np

from row_storage import CompleteRows, HERE, RawPool
from cache import Cache, R84
from routes import Client, compact, inputs
from server import Server

sys.path.insert(0, str(HERE.parent/"transfer"))
import transfer_io

CODECS = ("PlusByte","UniformParts","Fused")
BOTH = "PlusBoth"
ARMS = ("PlusBare","UniformBare",BOTH,"UniformBoth","QueryMemo","RawPool")


def compression_cost(keys):
    return sum(len(x) for x in keys)


def evaluate(records):
    writers = {c: Client(c) for c in CODECS}
    archives = {c: Server(c) for c in CODECS}
    states = {"PlusBare": CompleteRows("PlusByte",0), "UniformBare": CompleteRows("UniformParts",0),
              BOTH: CompleteRows("PlusByte",128), "UniformBoth": CompleteRows("UniformParts",128),
              "QueryMemo": Cache("QueryMemo",128), "RawPool": RawPool(128)}
    ref = Cache("Both",128)
    scheme = {"PlusBare":"PlusByte", BOTH:"PlusByte", "UniformBare":"UniformParts",
              "UniformBoth":"UniformParts","QueryMemo":"PlusByte","RawPool":"Fused"}
    seen = []
    queries = answer_rows = base = 0
    try:
        for i, (words, calls) in enumerate(records):
            words = tuple(words)
            seen.append(words)
            for c in CODECS:
                archives[c].write(i, words, writers[c].write(words, replies=True))
            base += min(26,(52*len(words)+7)//8)
            for state in states.values():
                state.write(words)
            ref.write(words)
            memo = states["QueryMemo"]
            def track_memo():
                live = compression_cost(memo.client.codes) + len(memo.meta)
                assert live <= base + 128
                memo.metrics["peak_client"] = max(memo.metrics["peak_client"], live)
            track_memo()
            for step, q in calls:
                expected = [(i, s) for i,s in enumerate(seen) if q in s]
                queries += 1
                answer_rows += len(expected)
                for k, s in states.items():
                    assert s.read(q, archives[scheme[k]]) == expected, (step, k)
                assert ref.read(q, archives["PlusByte"]) == expected
                track_memo()
        for c, a in archives.items():
            measured = sum(s.metrics["sql"] for k,s in states.items() if scheme[k] == c)
            if c == "PlusByte":
                measured += ref.metrics["sql"]
            assert measured == a.finish().get("selects",0)
    finally:
        for archive in archives.values():
            archive.db.close()
    out = {}
    for k,s in states.items():
        m = s.metrics
        assert m["reads"] == queries
        out[k] = {key:m[key] for key in ("sql","rows","blob","peak_client")}
        out[k]["exchange"] = 16*m["sql"]+8*m["rows"]+m["blob"]
        out[k]["duplicates"] = m["duplicate_rows" if k == "QueryMemo" else "duplicates"]
        assert m["peak_client"] <= base + (0 if k.endswith("Bare") else 128)
    assert all(out[BOTH][k] == ref.metrics[k] for k in ("sql","rows","blob"))
    return dict(queries=queries, answer_rows=answer_rows, base_final=base, arms=out)


def interval(records, treated, other):
    active = [r for r in records if r["queries"]]
    if not active:
        return None
    diff = np.array([(r["arms"][treated]["exchange"]-r["arms"][other]["exchange"])/r["queries"] for r in active])
    projects = sorted({r["project"] for r in active})
    ids = [projects.index(r["project"]) for r in active]
    result = dict(mean=float(diff.mean()), lower=int(sum(diff<0)), same=int(sum(diff==0)), higher=int(sum(diff>0)))
    if len(projects) > 1:
        boot = np.random.default_rng(850702).integers(len(projects), size=(10000,len(projects)))
        samples = np.bincount(ids,weights=diff)[boot].sum(axis=1)/np.bincount(ids)[boot].sum(axis=1)
        result["ci"] = np.quantile(samples,[.025,.975]).tolist()
    return result


def summarize(rows):
    out = {}
    for name in sorted({r["panel"] for r in rows.values()}):
        group = [r for _,r in sorted(rows.items()) if r["panel"] == name]
        groups = [("all",group)]
        if name.startswith("Spring"):
            groups += [("new",[r for r in group if r["new_project"]]),
                       ("seen",[r for r in group if not r["new_project"]])]
        for label, records in groups:
            assert len({r["task"] for r in records}) == len(records)
            active = [r for r in records if r["queries"]]
            totals = {}
            for c in ARMS:
                counts = sum((Counter(r["arms"][c]) for r in records),Counter())
                counts["peak_client"] = max((r["arms"][c]["peak_client"] for r in records),default=0)
                totals[c] = dict(counts)
            out[name+"/"+label] = dict(sessions=len(records),tasks=len(active),
                projects=len({r["project"] for r in active}),reads=sum(r["queries"] for r in active),
                answers=sum(r["answer_rows"] for r in active), totals=totals,
                contrasts={c:interval(records,BOTH,c) for c in ARMS if c!=BOTH})
    return out


def save(name, value, verify):
    path = HERE/name
    if verify:
        assert transfer_io.read(path)==value, name
        return
    body = compact(value)+b"\n"
    with path.open("xb") as file:
        file.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    rows = {}
    streams = [(name,sid,task,project,False,records) for name,sid,task,project,records in inputs()]
    streams += [("Spring"+name,sid,task,project,new,records)
                for name,sid,task,project,new,records in transfer_io.sessions()]
    for panel,sid,task,project,new,records in streams:
        rows[panel+"/"+sid] = dict(panel=panel,task=task,project=project,new_project=new,**evaluate(records))
    summary = summarize(rows)
    old = transfer_io.read(R84/"general/results.json.gz")
    for panel, source in old.items():
        for arm,codec in (("PlusBare","PlusByte"),("UniformBare","UniformParts")):
            reference = source["modes"][codec]["metrics"]
            curr = summary[panel+"/all"]["totals"][arm]
            assert [curr[k] for k in ("sql","rows","blob","exchange")] == [
                reference[k] for k in ("sql","rows","blob_bytes","modeled_bytes")]
    save("task_metrics.json.gz",rows,args.verify)
    save("results.json",summary,args.verify)
    print("Verified",len(rows),"sessions. Primary:",summary["Spring0/new"]["contrasts"]["QueryMemo"])


if __name__ == "__main__":
    main()
