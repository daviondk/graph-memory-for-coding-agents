"""Multiple independent memory streams. Output every fourth-file decision before scoring targets."""
import argparse
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from forecast import DEV, EXT, Fit, canonical, features, labels_dev, ranking_records, read_json, verified_rows


def predictions(verify):
    archived=verified_rows(ROOT,"rankings.jsonl.gz","sources.json","ranking_jsonl_sha256")
    sources=read_json(ROOT/"sources.json")
    assert len(archived)==261 and len(sources["artifacts"])==9
    assert {r["method"] for r in archived}=={"agentless","cosil","rrl"}
    training,loc=ranking_records()
    dev,_=features(training)
    fit=Fit(dev,labels_dev(),{r["id"]:r["files"] for r in training},None)
    out=[]
    sizes={}
    for method in ("agentless","cosil","rrl","locagent"):
        raw=loc if method=="locagent" else [r for r in archived if r["method"]==method]
        assert len({(r["id"],r["run"]) for r in raw})==87
        assert {(r["id"],r["run"]) for r in raw}=={(r["id"],r["run"]) for r in loc}
        for order in ("forward","reverse"):
            xx,sz=features(raw,reverse=order=="reverse")
            sizes[method+"_"+order]=sz
            for x in xx:
                x["scores"]=fit.scores(x)
                x["edge"]=x["n"]>=4 and x["degree"]>0
                out.append({"method":method,"order":order,**x})
    out.sort(key=lambda r:(r["method"],r["order"],r["repo"],r["id"],r["run"]))
    raw=canonical(out)
    info={"prediction_jsonl_sha256":sha256(raw).hexdigest(),"rows":len(out),"sizes":sizes}
    if verify:
        assert canonical(verified_rows(ROOT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256"))==raw
        assert read_json(ROOT/"prediction_manifest.json")==info
        print("Verified",len(out),"ordered graph snapshots and decisions.")
    else:
        (ROOT/"predictions.jsonl.gz").write_bytes(gzip.compress(raw,mtime=0))
        (ROOT/"prediction_manifest.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
        print("Sealed",len(out),"ordered records",info["prediction_jsonl_sha256"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    predictions(p.parse_args().verify)
