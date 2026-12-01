"""Independent schedule, path dictionary, pre-pause cache and posting oracle."""
import gzip
import hashlib
import json
from bisect import bisect_left
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
PANELS = {"r60":EXP/"graph_memory_round60/panel/events.json.gz",
          "r59":EXP/"graph_memory_round59/holdout/events.json.gz"}


def varint(x):
    out = bytearray()
    while x >= 128:
        out.append(128+(x%128))
        x //= 128
    out.append(x)
    return bytes(out)


def independently_schedule(items):
    mapping = {}
    events = []
    queries = []
    for chronological_index,(sha,paths) in enumerate(items):
        if len(paths) > 64:
            continue
        if chronological_index>=64 and len(paths)>=2:
            name = paths[int(sha,16)%len(paths)]
            queries.append((len(events),mapping.get(name, -1)))
        members = []
        for name in paths:
            if name not in mapping:
                mapping[name]=len(mapping)
            members.append(mapping[name])
        if len(members)>=2:
            events.append(set(members))
    return events,queries


def verify_project(items, rows):
    events, queries = independently_schedule(items)
    positions = [t for t,_ in queries]
    generated = set()
    for cut in range(len(events)//2,len(events)+1,8):
        for gap in (4,16,64):
            i = bisect_left(positions,cut+gap)
            if i<len(queries):
                generated.add((cut,gap,i))
    assert generated == {(r["cut"],r["pause"],r["query_index"]) for r in rows}
    assert len(generated) == len(rows)
    for r in rows:
        cut,t,f=r["cut"],r["target"],r["anchor"]
        assert queries[r["query_index"]]==(t,f)
        keys=[]
        for h,ff in reversed(queries):
            if h<cut and ff!=-1 and ff not in keys:
                keys.append(ff)
            if len(keys)==8:
                break
        assert r["n_keys"] == len(keys)
        known=f in keys
        before=tuple(i for i,files in enumerate(events[:cut]) if f in files)
        after=tuple(i for i,files in enumerate(events[:t]) if f in files)
        digest=hashlib.sha256(b"".join(varint(i) for i in after)).hexdigest()
        assert r["sha256_P"] == digest and r["n_ids"] == len(after)
        assert r["hit"] == known and r["prior_ids"] == (len(before) if known else 0)
        expected = ("unknown" if f==-1 else "miss") if not known else (
            "same" if before==after else "changed")
        assert expected==r["status"]
        assert r["missing_prefix_error"] == int(known and bool(before))
        assert r["read_bytes"]==r["write_bytes"]
        assert r["db_file_bytes"]>=r["read_bytes"]>0
        costs=r["cost"]
        if not known:
            assert costs["delta"]==costs["version"]==costs["full"]
        else:
            assert r["added"]==len(after)-len(before)
            rq = 2+len(varint(f))+len(varint(before[-1]+1 if before else 0))
            assert costs["version"][0]-costs["version"][1]==rq
            assert costs["delta"][0]-costs["delta"][1]==rq
            assert costs["version"][1]==(0 if expected=="same" else costs["full"][1])
            assert costs["adaptive"][0]==min(costs["delta"][0],costs["version"][0])
            assert costs["journal"]==costs["journal_gated"]
    return len(rows)


def main():
    raw=json.loads(gzip.decompress((HERE/"runs.json.gz").read_bytes()))
    counts={}
    for panel, source in PANELS.items():
        for name, items in json.loads(gzip.decompress(source.read_bytes())).items():
            key=panel+"/"+name
            counts[key]=verify_project(items,raw["cases"][key])
    rows = [r for vals in raw["cases"].values() for r in vals if r["pause"]==16]
    output={"verified_cases":counts,"verified_episodes_all_gaps":sum(counts.values()),
            "main_episodes":len(rows),"primary_state_file_bytes":sorted({r["db_file_bytes"] for r in rows}),
            "median_write_us":median(r["write_ns"] for r in rows)/1000,
            "median_read_us":median(r["read_ns"] for r in rows)/1000,
            "largest_real_gap":max(r["target"]-r["cut"] for r in rows),
            "primary_repos_observed":sum(any(r["pause"]==16 for r in rs) for rs in raw["cases"].values())}
    print(json.dumps(output,indent=2))


if __name__=="__main__":
    main()
