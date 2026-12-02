"""Project already vetted search/read observations with no file content or issue text in output."""
import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from iofiles import EXP, HERE, digest, read, store

PINS = {
    "graph_memory_round70/pinned/episodes.json.gz": "30804ead5aa60e3f2eb4b87be17c37d778e4188debb459bd9e1fd21b47087c3d",
    "graph_memory_round64/trace_read/sequences.json.gz": "0d7c177c07a19d9a4a9976789393042645840fd157cc3f586a3968c4d80226c8",
    "graph_memory_round67/unseen/prediction_seal.json": "86b3bf7d81a8d6c180097e3193fbdcd21c7747e36990c69b5ba1590f0e055b85",
    "graph_memory_round68/transfer_plan/events.json.gz": "18afa328e252c03e12485163422646e87df905f998c1feb5dccabf948cf82268",
    "graph_memory_round68/transfer_plan/mimo/events.json.gz": "25ab4c63412291df109ab826f2ae67979b0d1e5c9d4c43093f6a53964868da5b",
}
def load(name):
    path = EXP / name
    assert digest(path) == PINS[name]
    return read(path)


def lite():
    meta = {r["session"]:r["repo"] for r in load("graph_memory_round64/trace_read/sequences.json.gz")}
    out = {}
    for key,ep in load("graph_memory_round70/pinned/episodes.json.gz").items():
        sid = key.split("/")[0]
        out[key] = dict(repo=meta[sid], unit=sid, origin=sid,
                        rs=[[start,end,p,"read"] for start,end,p in ep["reads"]],
                        ss=[[t,ps] for t,_,ps in ep["search"]])
    return out, {"episodes":len(out)}


def swe_agent():
    swe = EXP / "graph_memory_round67/unseen"
    sys.path.insert(0,str(swe))
    from freeze import retrieve, SEARCH
    seal = load("graph_memory_round67/unseen/prediction_seal.json")
    assert digest(swe / "receipts.json.gz") == seal["receipts.json.gz"]
    assert digest(swe / "cohort.json") == seal["cohort_sha256"]
    expected = read(swe / "receipts.json.gz")
    roster = read(swe / "cohort.json")["tasks"]
    items = [(i,a,s) for i,s in sorted(roster.items()) for a in sorted(s["models"])]
    def one(spec):
        i,a,events,receipt = retrieve(spec)
        key = i + "/" + a
        assert all(receipt.get(f) == expected[key][f] for f in ("sha256","size","etag","steps")), key
        path_ids = {}
        def addr(p):
            return path_ids.setdefault(p,len(path_ids)+1)
        rs, ss = [], []
        for j,e in enumerate(events):
            if e[0] in SEARCH and e[1]:
                ss.append([j,[addr(p) for p in e[1]]])
            elif len(e) == 3:
                rs.append([j,j,addr(e[1]),e[0]])
        return key,dict(repo=roster[i]["repo"], unit=i, origin=key, rs=rs, ss=ss)
    with ThreadPoolExecutor(8) as pool:
        out = dict(pool.map(one,items))
    assert len(out) == len(expected) == 110
    return out,dict(sha256_verified=len(out), source_bytes=sum(r["size"] for r in expected.values()),
                    source_receipt_sha256=seal["receipts.json.gz"])


def split_intervals(reads):
    groups = []
    end = -1
    for r in sorted(reads):
        if r[0] > end:
            groups.append([])
        groups[-1].append(r)
        end = max(end,r[1])
    return groups


def additional(name):
    filename = "graph_memory_round68/transfer_plan/" + ("mimo/" if name == "mimo" else "") + "events.json.gz"
    bank = load(filename)
    out, counts = {}, Counter()
    counts["original_traces"] = len(bank)
    for row in bank:
        sid = row["trace"]
        mapping = {}
        def addr(p):
            return mapping.setdefault(p,len(mapping)+1)
        reads, search = [], []
        for start,end,kind,paths in row["events"]:
            assert start<end
            if kind=="read":
                reads.append([start,end,addr(paths),kind])
            else:
                assert kind=="list" and 0<len(paths)==len(set(paths))<=20
                search.append([end,[addr(p) for p in paths]])
        counts["input_reads"] += len(reads)
        counts["input_lists"] += len(search)
        groups = split_intervals(reads)
        active, after = [], -1
        def emit(until):
            ix = counts["episodes"]
            ls = sorted(e for e in search if after<e[0]<until)
            if active or ls:
                counts["episodes"] += 1
                counts["retained_reads"] += len(active)
                counts["retained_lists"] += len(ls)
                out[f"{sid}/{ix}"] = dict(repo=row["repo"],unit=row["task"],origin=sid,rs=active.copy(),ss=ls)
        for group in groups:
            if len(group) == 1:
                active.extend(group)
                continue
            emit(group[0][0])
            counts["overlapping_read_groups"] += 1
            counts["discarded_ambiguous_reads"] += len(group)
            active.clear()
            after = max(r[1] for r in group)
        emit(float("inf"))
    counts["discarded_lists_in_boundary"] = counts["input_lists"]-counts["retained_lists"]
    return out,dict(counts)


if __name__ == "__main__":
    entry = argparse.ArgumentParser(description=__doc__)
    entry.add_argument("--verify",action="store_true")
    args = entry.parse_args()
    output, sources = {}, {}
    for panel,build in [("lite",lite),("nvidia",lambda:additional("nvidia")),("mimo",lambda:additional("mimo")),("swe_agent",swe_agent)]:
        output[panel],sources[panel] = build()
        print(panel,sources[panel],flush=True)
    for filepath,data in (("streams.json.gz",output),("source.json",dict(pins=PINS,panels=sources))):
        if args.verify:
            assert read(HERE/filepath)==data
        else:
            store(HERE/filepath,data)
