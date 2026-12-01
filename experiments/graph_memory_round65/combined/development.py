"""Join prefix-visible search addresses and source imports without reading labels."""
import argparse
import csv
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

from policy import features, forecast, search_order

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND/"transfer"))
from predict import read, save


def build(cache,data,mapping, retain=False):
    import pyarrow.parquet as pq
    lookup={r["instance_id"]:r["base_commit"] for r in pq.read_table(data,columns=["instance_id","base_commit"]).to_pylist()}
    sessions={sha256(("trace-v1/"+r["trace_key"]).encode()).hexdigest()[:16]:lookup[r["instance_id"]]
              for r in csv.DictReader(mapping.read_text("utf-8-sig").splitlines())}
    catalogs={r["base"]:r for r in read(ROUND/"navigation/catalogs.json.gz")["catalogs"]}
    s=read(ROUND/"search/actor-inputs.json.gz")
    previous=None
    rows={}
    with gzip.open(ROUND/"navigation/predictions.jsonl.gz","rt",encoding="utf-8") as file:
        for line in file:
            q=json.loads(line)
            sid=q["session"]
            if previous!=sid:
                previous=sid
                base=sessions[sid]
                raw=(cache/(base+".paths.gz")).read_bytes()
                assert sha256(raw).hexdigest()==catalogs[base]["representation_sha256"]
                names=json.loads(gzip.decompress(raw))
                ids={sha256((sid+"/"+name).encode()).hexdigest()[:20]:i for i,name in enumerate(names)}
                assert len(ids)==len(names)
            key=f"{sid}/{q['episode']}/{q['step']}"
            search=s[key]
            if q["anchor"]<len(names):
                assert ids[search["current"]]==q["anchor"]
            assert search["repo"]==q["repo"]
            ordered=search_order([e["paths"] for e in search["events"] if retain or e["fresh"]])
            row=forecast(features(q),[ids[p] for p in ordered if p in ids])
            rows[key]=dict(repo=q["repo"],**row)
    assert rows.keys()==s.keys() and len(rows)==528
    return rows


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache",type=Path,default=Path("D:/CodexResearch/x20-r65-navigation"))
    cli.add_argument("--data",type=Path,default=Path("D:/CodexResearch/x20-swe-context/SWEContextBench_Lite_Experience.parquet"))
    cli.add_argument("--mapping",type=Path,default=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv"))
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--retain",action="store_true")
    args=cli.parse_args()
    rows=build(args.cache,args.data,args.mapping,args.retain)
    output=HERE/("development-stale.json.gz" if args.retain else "development-predictions.json.gz")
    if args.verify:
        assert read(output)==rows
    else:
        save(output,rows)
    print(len(rows),sha256(output.read_bytes()).hexdigest())
