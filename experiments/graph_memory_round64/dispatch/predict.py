"""Project the same past-only memory onto two published CodeNib pools, then seal ranks."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
R63 = HERE.parents[1] / "graph_memory_round63"
sys.path.insert(0,str(R63/"codenib"))
from rank_codenib import BASE, POLICY, URL, checked_source, digest, load_module, read, write

path_rank = load_module("path_rank", POLICY)
past = load_module("past", R63/"dense_transfer"/"prepare.py")
SOURCES = {
    "base06": ("rerank_predictions.json.gz", "53cfda2afede0ea8ec87e8586d2b25898fb3edaab639d263af8e0a9983bd5cb7", "rerank"),
    "base4": ("rerank_4b_predictions.json.gz", "b8adbc296b4840d9fa9970e32856ad23ff836f2a0ade575f20b035f12c4f2881", "rerank_4b"),
}
METHODS = ("native","history","unrestricted","gate","restricted","history_direction","path_direction","placebo")


def published(tag, cache):
    name, expected, _ = SOURCES[tag]
    file = cache/name
    if not file.exists():
        cache.mkdir(parents=True,exist_ok=True)
        with urllib.request.urlopen(URL+"rankings/"+name,timeout=60) as res:
            content = res.read()
        assert sha256(content).hexdigest()==expected
        file.write_bytes(content)
    assert digest(file)==expected
    return read(file)


def prepare(tag,cache):
    old = read(R63/"codenib"/"inputs.json.gz")
    rows = {}
    for item in published(tag,cache):
        q = item["sample_id"]
        old_row = old[q]
        assert item["status"]=="ok" and (item["repo"],item["base_commit"])==(old_row["repo"],old_row["base"])
        paths = item["ranked_files"]
        assert len(paths)==len(set(paths)) and len(paths)>=20
        rows[q] = {k:old_row[k] for k in ("kind","repo","base","anchors")}
        rows[q]["paths"] = paths[:20]
    assert set(rows)==set(old)
    rows = past.project(rows,read(R63/"dense_transfer"/"extra-history.json.gz"))
    for q,r in rows.items():
        r["status"] = old[q]["status"]
        if tag=="base4":
            assert all(old[q][field]==v for field,v in r.items())
    return rows


def restrict(mobile, full, supported):
    mobile_set = set(mobile)
    wanted = {c:i for i,c in enumerate([k for k in full if k in mobile_set])}
    position = {c:i for i,c in enumerate(mobile)}
    def key(c):
        i=position[c]
        target=min(i,wanted[c]) if c in supported else i
        return target, int(target==i), i
    result = iter(sorted(mobile,key=key))
    rebuilt=[next(result) if i in mobile_set else i for i in range(len(full))]
    assert sorted(rebuilt)==list(range(len(full)))
    stationary = {c for c in mobile if c not in supported or wanted[c]>=position[c]}
    assert [c for c in rebuilt if c in stationary]==[c for c in mobile if c in stationary]
    return rebuilt


def choose(q,row):
    existing, coverage = path_rank.build_row(q,row)
    paths = row["paths"]
    active = {i for slots in row["events"] for _,_,indices in slots for i in indices}
    mobile = [i for i,p in enumerate(paths) if p not in row["anchors"]]
    groups = defaultdict(list)
    for i in mobile:
        affinity = max((path_rank.similarity(paths[i],a) for a in row["anchors"]),default=(0,0,0,0,0))
        groups[affinity].append(i)
    placebo = set()
    for block in groups.values():
        members=sorted(block,key=lambda i:(sha256((q+chr(0)+paths[i]).encode()).digest(),i))
        for real,substitute in zip(members,members[1:]+members[:1]):
            if substitute in active:
                placebo.add(real)
    assert len(active)==len(placebo)==coverage["history_positive"]
    proposed = existing["path_history"]
    result = dict(native=existing["native"],history=existing["history"],unrestricted=proposed,
                  gate=proposed if active else existing["native"],restricted=restrict(mobile,proposed,active),
                  history_direction=restrict(mobile,existing["history"],active),
                  path_direction=restrict(mobile,existing["path"],active),
                  placebo=restrict(mobile,existing["path_reassigned"],placebo))
    return dict(orders=result,supported=sorted(active),surrogate=sorted(placebo))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect",action="store_true")
    parser.add_argument("--cache",type=Path,default=BASE)
    parser.add_argument("--verify",action="store_true")
    a=parser.parse_args()
    digest_map={}
    for tag in SOURCES:
        path=HERE/(tag+"-inputs.json.gz")
        if a.collect:
            new=prepare(tag,a.cache)
            if a.verify:
                assert new==read(path)
            else:
                write(path,new)
        rows=read(path)
        outcome={q:choose(q,x) for q,x in rows.items()}
        out=HERE/(tag+"-ranks.json.gz")
        if a.verify:
            assert read(out)==outcome
        else:
            write(out,outcome)
        digest_map[tag]=dict(inputs=digest(path),ranks=digest(out),release=SOURCES[tag][1],cases=len(rows))
    seal=dict(pools=digest_map,actor=digest(Path(__file__)),protocol=digest(HERE/"PROTOCOL.md"),parent_actor=digest(POLICY))
    if a.verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print(seal)


if __name__=="__main__":
    main()
