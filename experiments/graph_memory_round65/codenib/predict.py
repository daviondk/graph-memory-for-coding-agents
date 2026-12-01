"""Freeze 345 target-free shortlist permutations for both published CodeNib systems."""
from collections import Counter
import gzip
import json
from pathlib import Path,PurePosixPath
import sys
from collect import CACHE,DISPATCH,EXP,HERE,digest,read,write
from links import project,targets,view
sys.path.insert(0,str(EXP/"graph_memory_round63/path_control"))
from rank import build_row

RULES=("native","path","history","path_history","restricted","native_content","path_history_content","restricted_content","placebo")
def promote(carrier,locked,evidence,paths,placebo=False):
    mobile=[i for i in carrier if i not in locked]
    keep=min(1,len(mobile))
    picks=[i for i in mobile[keep:] if i in evidence][:2]
    selected=list(picks)
    if placebo:
        options=[i for i in mobile[keep:] if i not in evidence]
        selected=[]
        for i in picks:
            ext=PurePosixPath(paths[i]).suffix
            nearby=[j for j in options if PurePosixPath(paths[j]).suffix==ext]
            if nearby:
                candidate=min(nearby,key=lambda j:(abs(mobile.index(i)-mobile.index(j)),mobile.index(j)))
                selected.append(candidate)
                options.remove(candidate)
    reordered=mobile[:keep]+selected+[i for i in mobile[keep:] if i not in selected]
    it=iter(reordered)
    out=[i if i in locked else next(it) for i in carrier]
    assert set(out)==set(carrier) and len(out)==len(carrier) and (not mobile or reordered[0]==mobile[0])
    assert all(out.index(i)==carrier.index(i) for i in locked)
    return out,selected


def project_sources(source):
    out={}
    for id_,r in source["receipts"].items():
        if r["status"]!="ok":
            continue
        blob=(CACHE/(id_+".bin")).read_bytes()
        assert len(blob)==r["bytes"] and digest(blob)==r["sha256"]
        out[id_]=project(r["path"],r["repo"],view(blob))
    return out


def predict(tag,src,sp):
    inputs=read(DISPATCH/(tag+"-inputs.json.gz"))
    frozen=read(DISPATCH/(tag+"-ranks.json.gz"))
    rows={}
    for q,r in sorted(inputs.items()):
        paths=r["paths"]
        old,_=build_row(q,r)
        orders={k:old[k] for k in ("native","path","history","path_history")}
        assert old["path_history"]==frozen[q]["orders"]["unrestricted"]
        assert old["history"]==frozen[q]["orders"]["history"]
        orders["restricted"]=frozen[q]["orders"]["restricted"]
        sid=src["queries"][q]
        idset=set()
        if sid in sp:
            rec=src["receipts"][sid]
            assert (r["repo"],r["base"],r["anchors"][0])==(rec["repo"],rec["base"],rec["path"])
            hit=targets(sp[sid],rec["path"],r["repo"],paths)
            idset={i for i,p in enumerate(paths) if p in hit}
        locked={i for i,p in enumerate(paths) if p in r["anchors"]}
        selected={}
        for name,base,sham in (("native_content","native",False),("path_history_content","path_history",False),
                               ("restricted_content","restricted",False),("placebo","path_history",True)):
            orders[name],selected[name]=promote(orders[base],locked,idset,paths,sham)
        rows[q]=dict(orders=orders,matched=sorted(idset),locked=sorted(locked),selected=selected,source_id=sid)
    assert len(rows)==len(inputs)==345
    return rows


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--replay",action="store_true",help="verify predictions from released parsed dependencies, without source bytes")
    args=parser.parse_args()
    src=read(HERE/"sources.json.gz")
    if args.replay:
        sp=read(HERE/"source-refs.json.gz")
    else:
        sp=project_sources(src);write("source-refs.json.gz",sp)
    seal=dict(rules=RULES,protocol_sha256=digest((HERE/"PROTOCOL_RU.md").read_bytes()),
              source_manifest_sha256=digest((HERE/"sources.json.gz").read_bytes()),refs_sha256=digest((HERE/"source-refs.json.gz").read_bytes()),
              r54_parser_sha256=digest((EXP/"graph_memory_round54/code_links/edges.py").read_bytes()),pools={})
    for tag in ("base4","base06"):
        rows=predict(tag,src,sp);file=HERE/(tag+"-ranks.json.gz")
        if args.replay:
            assert rows==read(file)
        else:
            write(file.name,rows)
        seal["pools"][tag]=dict(n=len(rows),ranks_sha256=digest(file.read_bytes()),inputs_sha256=digest((DISPATCH/(tag+"-inputs.json.gz")).read_bytes()))
    if args.replay:
        assert json.loads((HERE/"seal.json").read_bytes())==json.loads(json.dumps(seal))
    else:
        write("seal.json",seal)
    print("Frozen",len(rows),"IDs per pool;",[(t,v["ranks_sha256"]) for t,v in seal["pools"].items()])


if __name__=="__main__":
    main()
