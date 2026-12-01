"""Emit target-free per-prefix rankings. Labels are generated separately after the ranking digest is published."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
from catalog import DATA, DEFAULT_CACHE, HERE, digest, repos_and_tasks
from observations import assert_r64, extract, frozen_r64
from ranking import RULES, features, orders, prepare

LIB = Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")


def session_id(key):
    return digest(("trace-v1/"+key).encode())[:16]


def json_bytes(obj):
    return json.dumps(obj,separators=(",",":"),sort_keys=True).encode()


def trace_index():
    ref = frozen_r64()
    metas = {r["instance_id"]:r for r in repos_and_tasks()}
    imap = {r["trace_key"]:metas[r["instance_id"]] for r in csv.DictReader(LIB.open())}
    return ref, imap


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=DEFAULT_CACHE)
    args=parser.parse_args()
    index=json.loads(gzip.decompress((HERE/"catalogs.json.gz").read_bytes()))
    catalogs={r["base"]:r for r in index["catalogs"]}
    ref, imap = trace_index()
    full=hashlib.sha256()
    projected={}
    total=0
    sessions=0
    with (HERE/"predictions.jsonl.gz").open("wb") as file, gzip.GzipFile(fileobj=file,mode="wb",mtime=0,compresslevel=6,filename="") as out:
        for key in sorted(imap):
            sid=session_id(key)
            prev=ref[sid]
            if prev.get("excluded"):
                continue
            meta=imap[key]
            base=meta["base_commit"]
            catalog=catalogs[base]
            raw=(DATA/"traces"/(key+".jsonl")).read_bytes()
            assert digest(raw)==prev["sha256"]
            runs=extract(raw)
            assert_r64(runs,prev)
            if "paths" in catalog:
                saved=(args.cache/(base+".paths.gz")).read_bytes()
                assert digest(saved)==catalog["representation_sha256"]
                paths=json.loads(gzip.decompress(saved))
                assert paths==sorted(set(paths))
            else:
                paths=[]
            pathset=set(paths)
            ids={p:i for i,p in enumerate(paths)}
            feature_table={p:features(p) for p in paths}
            mapping={}
            for ep,run in enumerate(runs):
                history=[]
                for t,(anchor,body) in enumerate(run):
                    read_id=mapping.setdefault(anchor,len(mapping))
                    ix=ids.setdefault(anchor,len(ids))
                    feature_table.setdefault(anchor,features(anchor))
                    history.append(anchor)
                    if t+1==len(run):
                        continue
                    if "paths" in catalog:
                        q=prepare(anchor,body,history,pathset,ids,feature_table)
                    else:
                        q=dict(lex=[],path=[],seen=[],edges=[],placebo=[])
                    packed_orders=orders(q)
                    assert all(len(s)==len(q["lex"]) and set(s)==set(q["lex"]) for s in packed_orders)
                    assert ix not in q["lex"] and len(q["lex"])==len(set(q["lex"]))
                    full.update(json_bytes([sid,ep,t,packed_orders])+b"\n")
                    q.update(session=sid,repo=prev["repo"],episode=ep,step=t,anchor=ix,read_id=read_id,
                             catalog_size=len(paths),anchor_in_catalog=anchor in pathset,catalog_ok="paths" in catalog)
                    out.write(json_bytes(q)+b"\n")
                    total+=1
            projected[sid]={rid:ids[p] for p,rid in mapping.items()}
            sessions+=1
    # Used only by the independent label exporter. No paths or labels enter the published rank manifest.
    (args.cache/"observed_to_catalog.json").write_bytes(json_bytes(projected))
    seal=dict(rules=RULES,ranking_arrays_sha256=full.hexdigest(),predictions_file_sha256=digest((HERE/"predictions.jsonl.gz").read_bytes()),
              catalogs_file_sha256=digest((HERE/"catalogs.json.gz").read_bytes()),rows=total,approved_sessions_checked=sessions,
              fixed_input_sha256=digest((HERE/"PROTOCOL_RU.md").read_bytes()),
              amendment_sha256=digest((HERE/"CATALOG_AMENDMENT_RU.md").read_bytes()),
              observed_id_map_sha256=digest((args.cache/"observed_to_catalog.json").read_bytes()),
              steps="No target scoring or rank matches were performed by this command.")
    (HERE/"prediction_seal.json").write_text(json.dumps(seal,indent=2)+"\n",encoding="utf8")
    print("Frozen",total,"rank queries",seal["ranking_arrays_sha256"],"packed", (HERE/"predictions.jsonl.gz").stat().st_size,"bytes")


if __name__=="__main__":
    main()
