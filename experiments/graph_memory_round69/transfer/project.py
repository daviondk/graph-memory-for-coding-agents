"""Reproduce the two preregistered search-only panels from their frozen historical inputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
SWE=EXP/"graph_memory_round67/unseen"
NVIDIA=EXP/"graph_memory_round68/transfer_plan/events.json.gz"
NVIDIA_SHA="18afa328e252c03e12485163422646e87df905f998c1feb5dccabf948cf82268"


def read(path):
    buf=path.read_bytes()
    return json.loads(gzip.decompress(buf) if path.suffix==".gz" else buf)


def persist(name,value,verify):
    path=HERE/name
    buf=(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert value==read(path),name
    else:
        path.write_bytes(gzip.compress(buf,mtime=0) if name.endswith(".gz") else buf)


def serialize(rows):
    mapping={}
    result=[]
    last=-1
    for step,paths in rows:
        assert step>last and 1<=len(paths)==len(set(paths))<=20
        last=step
        result.append([step,len(paths),[mapping.setdefault(p,len(mapping)+1) for p in paths]])
    return result


def panel(rows):
    events={sid:es for sid,es,_ in rows}
    assert len(rows)==len(events)
    receipts={sid:receipt for sid,_,receipt in rows}
    counts=[len(es) for es in events.values()]
    summary=dict(trajectories=len(rows),with_search=sum(bool(n) for n in counts),
                 empty=counts.count(0),accepted_events=sum(counts),maximum=max(counts,default=0),
                 memberships=sum(len(ps) for es in events.values() for _,_,ps in es))
    return events,receipts,summary


def project_swe():
    # Import the exact pinned paired-run parser in its own normal path environment.
    # Avoid exposing the local script as the legacy parser's module named "project".
    sys.path.insert(0,str(SWE))
    from freeze import retrieve,SEARCH
    seal=read(SWE/"prediction_seal.json")
    for name,key in [("cohort.json","cohort_sha256"),("receipts.json.gz","receipts.json.gz")]:
        assert sha256((SWE/name).read_bytes()).hexdigest()==seal[key]
    roster=read(SWE/"cohort.json")["tasks"]
    expected=read(SWE/"receipts.json.gz")
    items=[(issue,model,row) for issue,row in sorted(roster.items()) for model in sorted(row["models"])]
    assert len(items)==len(expected)==seal["actors"]==110
    def one(item):
        issue,actor,events,receipt=retrieve(item)
        key=issue+"/"+actor
        assert "error" not in receipt,(key,receipt)
        old=expected[key]
        assert all(receipt[k]==old[k] for k in ("sha256","size","etag","steps"))
        projected=serialize((i,event[1]) for i,event in enumerate(events) if event[0] in SEARCH and event[1])
        sid=sha256(("search-only/"+key).encode()).hexdigest()[:20]
        return sid,projected,dict(source_sha256=receipt["sha256"],source_bytes=receipt["size"],
                                  source_steps=receipt["steps"],search_calls=sum(e[0] in SEARCH for e in events))
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows=list(pool.map(one,items))
    result,receipts,summary=panel(rows)
    summary.update(verified_objects=len(receipts),issues=len(roster),projects=len({v["repo"] for v in roster.values()}),
                   search_calls=sum(r["search_calls"] for r in receipts.values()),
                   source_bytes=sum(r["source_bytes"] for r in receipts.values()),
                   cohort_sha256=seal["cohort_sha256"],old_receipts_sha256=seal["receipts.json.gz"])
    return result,receipts,summary


def project_nvidia():
    assert sha256(NVIDIA.read_bytes()).hexdigest()==NVIDIA_SHA
    rows=[]
    for trace in read(NVIDIA):
        search=sorted((done,ps) for call,done,kind,ps in trace["events"] if kind=="list" and ps)
        rows.append((trace["trace"],serialize(search),dict(accepted=len(search))))
    events,receipts,summary=panel(rows)
    summary.update(source_bank_sha256=NVIDIA_SHA)
    return events,receipts,summary


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    all_receipts,summary={},{}
    for label,callback in [("nvidia",project_nvidia),("swe-agent",project_swe)]:
        events,all_receipts[label],summary[label]=callback()
        persist(label+".json.gz",events,args.verify)
        print(label,summary[label],flush=True)
    persist("receipts.json.gz",all_receipts,args.verify)
    persist("inputs.json",summary,args.verify)
