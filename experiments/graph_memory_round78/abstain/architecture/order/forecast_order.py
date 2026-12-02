"""Compute candidate-specific previous-donor masks and blocked chronological decisions, without reading gold."""
import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path, PurePosixPath
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[1]))
from forecast import canonical, ranking_records, read_json, verified_rows
from project_clock import calendar

NAMES=("agentless","cosil","rrl","locagent")


def donor_masks(files):
    """Each bit indexes one other issue in this same repository, architecture and run."""
    prefix=list(map(lambda p:set(p[:4]),files))
    result=[]
    for i,paths in enumerate(files):
        same_file=shared_pair=0
        if len(paths)>=4:
            target=paths[3]
            anchors=set(paths[:3])
            for j,donor in enumerate(prefix):
                if i!=j and target in donor:
                    same_file |= 1<<j
                    if anchors & donor:
                        shared_pair |= 1<<j
        assert same_file & shared_pair == shared_pair
        result.append((same_file,shared_pair))
    return result


def selftest():
    paths=[list("abcz"),list("axrz"),list("quzb"),list("qatj"),list("bcz")]
    masks=donor_masks(paths)
    decisions=[0]*len(paths)
    for order in permutations(range(len(paths))):
        edges=set()
        seen=0
        for i in order:
            prefix=paths[i][:4]
            current=len(prefix)>=4 and any(frozenset((p,prefix[3])) in edges for p in prefix[:3])
            assert current==bool(seen&masks[i][1])
            decisions[i]+=current
            for j,a in enumerate(prefix):
                for b in prefix[j+1:]:
                    edges.add(frozenset((a,b)))
            seen|=1<<i
    assert all(120*pair.bit_count()==k*(1+pair.bit_count()) for (_,pair),k in zip(masks,decisions))


def run(verify):
    selftest()
    calendar(True)
    clock={r["id"]:r for r in read_json(ROOT/"calendar.json")["rows"]}
    source=verified_rows(ROOT.parent,"rankings.jsonl.gz","sources.json","ranking_jsonl_sha256")
    _,loc=ranking_records()
    source=source+[{"method":"locagent",**r} for r in loc]
    old=verified_rows(ROOT.parent,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    previous={(r["method"],r["run"],r["id"],r["order"]):r for r in old}
    use_exact=all(r["timestamp"] for r in clock.values())
    grouped=defaultdict(list)
    for r in source:
        grouped[r["repo"],r["method"],r["run"]].append(r)
    out=[]
    for (repo,method,run),records in sorted(grouped.items()):
        records.sort(key=lambda r:r["id"])
        files=[r["files"] for r in records]
        n=len(records)
        masks=donor_masks(files)
        for i,(r,(seen,edges)) in enumerate(zip(records,masks)):
            key=r["id"]
            dates=[clock[rec["id"]] for rec in records]
            mask_forward=(1<<i)-1
            mask_reverse=((1<<n)-1)^((1<<(i+1))-1)
            for name,mask in (("forward",mask_forward),("reverse",mask_reverse)):
                orig=previous[method,run,key,name]
                assert bool(mask&edges)==orig["edge"] and bool(mask&seen)==orig.get("pop",False)
            tsname="timestamp" if use_exact else "day"
            earlier={}
            for name,field in (("time",tsname),("day","day")):
                mask=sum(1<<j for j,donor in enumerate(dates) if donor[field]<dates[i][field])
                earlier[name]={"edge":bool(mask&edges),"pop":bool(mask&seen)}
            out.append({"repo":repo,"method":method,"run":run,"id":key,"index":i,
                        "n":len(files[i]),"local":previous[method,run,key,"forward"].get("local",False),
                        "seen_mask":seen,"edge_mask":edges,"opportunities":edges.bit_count(),
                        "length_score":previous[method,run,key,"forward"]["scores"].get("LENGTH",0.),**earlier})
    out.sort(key=lambda r:(r["repo"],r["method"],r["run"],r["index"]))
    blob=canonical(out)
    info={"prediction_jsonl_sha256":sha256(blob).hexdigest(),"rows":len(out),"time_field":"timestamp" if use_exact else "day"}
    if verify:
        assert canonical(verified_rows(ROOT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256"))==blob
        assert info==read_json(ROOT/"prediction_manifest.json")
        print("Verified",len(out),"donor masks, two ordered replays and time-blocked decisions.")
    else:
        (ROOT/"predictions.jsonl.gz").write_bytes(gzip.compress(blob,mtime=0))
        (ROOT/"prediction_manifest.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
        print("Sealed",len(out),"donor masks and time-blocked decisions;",info["prediction_jsonl_sha256"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    run(p.parse_args().verify)
