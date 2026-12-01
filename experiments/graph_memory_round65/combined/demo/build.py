"""Build the standalone navigation demonstration from sealed rankings, grades, and public path catalogs."""
import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
COMBINED=HERE.parent
REPLICATION=COMBINED.parent/"navigation/replication"
DEFAULT=Path("D:/CodexResearch/x20-r65-navigation/replication")
sys.path.insert(0,str(COMBINED))
from policy import variants,after

MODES=("base","search","imports","combined")
def load(path):
    raw=Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if Path(path).suffix==".gz" else raw)


def build(cache):
    published={g["q"]:g for g in load(COMBINED/"external-grades.json.gz")}
    forecasts=load(COMBINED/"external-predictions.json.gz")
    receipts=load(REPLICATION/"catalogs.json.gz")
    checks={c["base"]:c["bytes_sha256"] for repo in receipts for c in repo["catalogs"]}
    catalog={}
    aliases=load(cache/"off_catalog_paths.json.gz")
    labels={(l["issue"],l["actor"],l["source_step"]):l for l in load(REPLICATION/"labels.json.gz")}
    path_dict={}
    cases=[];expect={}
    for line in gzip.open(REPLICATION/"predictions.jsonl.gz","rb"):
        q=json.loads(line);issue,actor,source=q["issue"],q["actor"],q["source_step"]
        label=labels[issue,actor,source];target_step=label["target_step"];y=label["target"]
        key=f"{issue}/{actor}/{target_step}"
        pub=published[key];plan=forecasts[key]
        assert source==plan["source"]
        sha=q["base"]
        if sha not in catalog:
            blob=(cache/(sha+".paths.gz")).read_bytes()
            assert hashlib.sha256(blob).hexdigest()==checks[sha]
            catalog[sha]=json.loads(gzip.decompress(blob))
        paths=catalog[sha];outside=aliases[issue+"/"+actor]
        def fid(i):
            path=paths[i] if i<len(paths) else outside[str(i)]
            return path_dict.setdefault(path,len(path_dict))
        base=q["seen"]+[c for c in q["path"] if c not in set(q["seen"])]
        keep=plan["keep"];assert keep==min(len(base),max(1,len(q["seen"])))
        assert plan["pool"]==len(base)
        raw=base.index(y)+1 if y in base else 0
        assert raw==pub["ranks"]["base"]
        modes=variants(plan)
        vignette=dict(key=key,issue=issue,actor=actor,repo=q["repo"],sourceStep=source,targetStep=target_step,source=fid(q["anchor"]),
                      target=fid(y),targetRank=raw,novel=label["novel"],seen=len(q["seen"]),pool=len(base),keep=keep,
                      base=[fid(c) for c in base[:8]],search=[[p,fid(base[p-1])] for p in plan["search"]],
                      imports=[[p,fid(base[p-1])] for p in plan["imports"]])
        checks_case={}
        for mode in MODES:
            offsets=modes[mode]
            lift=[base[o-1] for o in offsets]
            perm=base[:keep]+lift+[p for p in base[keep:] if p not in lift]
            assert len(perm)==len(set(perm))==len(base)
            truth=perm.index(y)+1 if y in perm else 0
            assert truth==pub["ranks"][mode]==after(raw,keep,offsets)
            checks_case[mode]=dict(rank=truth,firstFive=[fid(t) for t in perm[:5]])
        expect[key]=checks_case
        cases.append(vignette)
    cases.sort(key=lambda c:(c["repo"],c["issue"],c["actor"],c["targetStep"]))
    assert len(cases)==len(expect)==len(published)==179
    hits=lambda rank:0<rank<=3
    choose=lambda pred: next(c["key"] for c in cases if pred(c,published[c["key"]]["ranks"]))
    examples=[
        ["Import covers a search miss",choose(lambda c,r:hits(r["combined"]) and not hits(r["search"]) and hits(r["imports"]))],
        ["Search covers an import miss",choose(lambda c,r:hits(r["combined"]) and not hits(r["imports"]) and bool(c["imports"]) and bool(c["search"]))],
        ["Target moves down",choose(lambda c,r:r["base"]>0 and r["combined"]>r["base"] and not hits(r["combined"]))]
    ]
    dataset=dict(paths=list(path_dict),cases=cases,examples=examples)
    compact=lambda v:json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"))
    payload=compact(dataset).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    template=(HERE/"page.tpl").read_text(encoding="utf-8-sig")
    assert template.count("/* DATA */")==1
    (HERE/"navigation.html").write_text(template.replace("/* DATA */",payload),encoding="utf8",newline="\n")
    (HERE/"expected.json.gz").write_bytes(gzip.compress(compact(expect).encode(),mtime=0))
    print("Built",len(cases),"transitions with",len(path_dict),"public path names. Bytes:",(HERE/"navigation.html").stat().st_size)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=DEFAULT)
    build(parser.parse_args().cache)
