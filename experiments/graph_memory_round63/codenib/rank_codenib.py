"""Apply the frozen path-control implementation to archived predictions from the CodeNib cross-encoder."""
import argparse
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
EXP = ROUND.parent
DENSE = ROUND / "dense_transfer"
BASE = Path("D:/CodexResearch/x20-r63-codenib-input")
URL = "https://huggingface.co/datasets/sysevol-ai/codenib-arb-rankings/resolve/9ac10c350738533b5444cf4e68ac9a3b83531d24/"
RANK_FILE = "rerank_4b_predictions.json.gz"
RECEIPT = "arb_full.json"
RANK_SHA = "b8adbc296b4840d9fa9970e32856ad23ff836f2a0ade575f20b035f12c4f2881"
RECEIPT_SHA = "fcea25b52aa465da724c70d0f9e3880fe40e02408c57d393ae60f04e1ffa67d9"
POLICY_SHA = "d8e6e729902ef78dc37eb4e9b01407df2bc0a7fa582bc4c87836e798beec6f09"
PROTOCOL_SHA = "8d5542b5dbe842a280606abc31fe8968254ffdd2a915b3742cd804692f8a44b9"
POLICY = ROUND/"path_control"/"rank.py"


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def read(p):
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix==".gz" else raw)


def write(p,obj):
    zipped=p.suffix == ".gz"
    raw=(json.dumps(obj,sort_keys=True,indent=None if zipped else 2,separators=(",",":") if zipped else None)+"\n").encode()
    p.write_bytes(gzip.compress(raw,mtime=0) if zipped else raw)


def checked_source(cache, filename, expected):
    target = cache / filename
    if not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True)
        suffix = "rankings/"+filename if filename == RANK_FILE else filename
        with urllib.request.urlopen(URL+suffix,timeout=60) as source:
            data=source.read()
        assert sha256(data).hexdigest()==expected
        target.write_bytes(data)
    assert digest(target)==expected
    return read(target)


def load_module(name, path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def project(cache):
    published=checked_source(cache,RANK_FILE,RANK_SHA)
    dense=read(DENSE/"inputs.json.gz")
    edit=read(ROUND/"external"/"inputs.json.gz")["tasks"]
    assert len(dense)==287 and len(edit)==58 and not (set(dense)&set(edit))
    tasks={}
    for q,r in dense.items():
        tasks[q]={k:r[k] for k in ("kind","repo","base","anchors")}
    disabled={}
    for q,r in edit.items():
        if "disabled" in r:
            disabled[q]=r["disabled"]
        tasks[q]=dict(kind="edit2ripple",repo=r["repo"],base=r["base"],anchors=[r["anchor"]] if q not in disabled else [])
    assert len(disabled)==4 and len(published)==len(tasks)==345
    assert {r["sample_id"] for r in published}==set(tasks)
    for r in published:
        q=r["sample_id"]
        row=tasks[q]
        assert r["status"]=="ok" and (r["repo"],r["base_commit"])==(row["repo"],row["base"])
        unique=list(dict.fromkeys(r["ranked_files"]))
        assert len(unique)==len(r["ranked_files"])>=20
        row["paths"]=unique[:20]
        row["depth"]=len(unique)
    # Full past-event paths are needed to project a different candidate set.
    preparation=load_module("dense_projection",DENSE/"prepare.py")
    rows=preparation.project(tasks,read(DENSE/"extra-history.json.gz"))
    for q,r in rows.items():
        if q in disabled:
            r["status"]="edit_disabled_"+disabled[q]
        assert not r["anchors"] or r["prefix_length"]==64
    return rows


def predict(rows):
    assert digest(POLICY)==POLICY_SHA
    policy=load_module("path_actor",POLICY)
    ranks={}
    coverage={}
    for q,r in sorted(rows.items()):
        selected={k:r[k] for k in ("paths","anchors","events")}
        ranks[q],coverage[q]=policy.build_row(q,selected)
        assert all(sorted(v)==list(range(20)) for v in ranks[q].values())
    return ranks,coverage


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--cache",type=Path,default=BASE)
    cli.add_argument("--prepare",action="store_true",help="Recompute compact inputs from the published prediction archive")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    assert digest(HERE/"PROTOCOL_RU.md")==PROTOCOL_SHA
    if args.prepare:
        projected=project(args.cache)
        if args.verify:
            assert read(HERE/"inputs.json.gz")==projected
        else:
            write(HERE/"inputs.json.gz",projected)
    rows=read(HERE/"inputs.json.gz")
    predictions,coverage=predict(rows)
    for f,obj in (("ranks.json.gz",predictions),("coverage.json.gz",coverage)):
        if args.verify:
            assert obj==read(HERE/f)
        else:
            write(HERE/f,obj)
    seal=dict(inputs=digest(HERE/"inputs.json.gz"),ranks=digest(HERE/"ranks.json.gz"),coverage=digest(HERE/"coverage.json.gz"),
              source=RANK_SHA,protocol=PROTOCOL_SHA,policy=POLICY_SHA,actor=digest(HERE/"rank_codenib.py"),queries=len(rows))
    if args.verify:
        assert seal==read(HERE/"seal.json")
    else:
        write(HERE/"seal.json",seal)
    print(seal)
