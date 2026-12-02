"""Build a self-contained HTML from immutable, anonymized local evidence."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def bundle():
    paths={"swe":ROUND/"reachability/swe.json.gz","mimo68":ROUND/"reachability/mimo.json.gz",
           "mimo69":ROUND/"external/observations.json.gz"}
    panels={"swe":load(paths["swe"]),"mimo68":load(paths["mimo68"])}
    panels["mimo69"]={}
    for trace,source in load(paths["mimo69"]).items():
        ids={}
        seq=[]
        for point,kind,data in source["events"]:
            if kind=="search":
                seq.append([point,len(data),[ids.setdefault(p,len(ids)+1) for p in data]])
        panels["mimo69"][trace]=seq
    labels={"swe":"SWEContextBench","mimo68":"MiMo · first panel","mimo69":"MiMo · held-out panel"}
    datasets={}
    for key,panel in panels.items():
        included={k:v for k,v in sorted(panel.items()) if v}
        assert all(len({e[0] for e in seq})==len(seq) for seq in included.values())
        assert all(1<=n<=20 and n==len(set(ps))==len(ps)
                   for seq in included.values() for _,n,ps in seq)
        datasets[key]=dict(name=labels[key],total=len(panel),bank=included,
                           digest=hashlib.sha256(paths[key].read_bytes()).hexdigest())
    return datasets


def render():
    data=json.dumps(bundle(),ensure_ascii=True,separators=(",",":"))
    assert "<" not in data
    return ((HERE/"page.tpl").read_text(encoding="utf-8").replace("__EVIDENCE__",data)
            .replace("__RANK_JS__",(HERE/"rank.js").read_text(encoding="utf-8")))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    out=HERE/"file-reachability.html"
    blob=render().encode()
    if args.verify:
        assert out.read_bytes()==blob
    else:
        out.write_bytes(blob)
    print(len(blob),hashlib.sha256(blob).hexdigest())
