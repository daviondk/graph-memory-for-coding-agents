"""Positive-only ancestry refinement from a bounded treeless Git object graph."""
import argparse
from collections import Counter, defaultdict, deque
from hashlib import sha1,sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[2]))
from forecast import read_json,verified_rows
import importlib.util
spec=importlib.util.spec_from_file_location("ancestry_proofs",ROOT/"project.py")
proofs=importlib.util.module_from_spec(spec)
spec.loader.exec_module(proofs)


def git(where,*args):
    return subprocess.check_output(["git","--git-dir",str(where),*args],stderr=subprocess.DEVNULL)


def read_receipt(where,repo,src,dst):
    defined={}
    for line in git(where,"rev-list","--parents",dst).decode().splitlines():
        bits=line.split()
        defined[bits[0]]=bits[1:]
    path=proofs.chain(defined,dst,src)
    assert path, "The shallow graph must supply a positive chain. A missing path is inconclusive."
    edges=[]
    for older,child in zip(path[1:],path):
        data=git(where,"cat-file","commit",child)
        object_input=b"commit "+str(len(data)).encode()+b"\0"+data
        assert sha1(object_input).hexdigest()==child
        parents=[line[7:].decode() for line in data.split(b"\n\n",1)[0].splitlines() if line.startswith(b"parent ")]
        assert older in parents
        edges.append({"child":child,"parents":parents,"object_bytes":len(data),"object_sha256":sha256(object_input).hexdigest()})
    obj=Counter(git(where,"cat-file","--batch-all-objects","--unordered","--batch-check=%(objecttype)").decode().splitlines())
    assert set(obj)=={"commit"}
    return {"repo":repo,"donor_fix":src,"target_base":dst,"depth":128,"filter":"tree:0",
            "types_in_source_cache":dict(obj),"positive_path_child_to_parent":path,"objects":edges}


def refine(where,verify):
    raw=read_json(ROOT/"ancestry.json")
    clock=read_json(ROOT.parent/"calendar.json")
    dates={r["id"]:r for r in clock["rows"]}
    missing=[r for r in raw["proofs"] if r["value"]=="unknown"]
    first=min(missing,key=lambda r:dates[r["target"]]["timestamp"])
    src,dst=dates[first["donor"]]["fix"],dates[first["target"]]["base"]
    receipt=read_json(ROOT/"commit-receipt.json") if where is None else read_receipt(where,first["repo"],src,dst)
    assert receipt["donor_fix"]==src and receipt["target_base"]==dst
    path=receipt["positive_path_child_to_parent"]
    assert path[0]==dst and path[-1]==src and len(set(path))==len(path)
    assert len(receipt["objects"])==len(path)-1 and set(receipt["types_in_source_cache"])=={"commit"}
    for child,parent,record in zip(path,path[1:],receipt["objects"]):
        assert record["child"]==child and parent in record["parents"] and len(record["object_sha256"])==64
    graphs=defaultdict(lambda:defaultdict(set))
    for r in clock["rows"]:
        graphs[r["repo"]][r["base"]].add(r["fix"])
    refined={}
    for r in raw["proofs"]:
        if r["value"]=="yes":
            graphs[r["repo"]][dates[r["donor"]]["fix"]].add(dates[r["target"]]["base"])
        refined[r["donor"],r["target"]]=r["value"]
    graphs[first["repo"]][src].add(dst)
    extra=[]
    for r in missing:
        a,b=dates[r["donor"]]["fix"],dates[r["target"]]["base"]
        chain=proofs.chain(graphs[r["repo"]],a,b)
        assert chain
        refined[r["donor"],r["target"]]="yes"
        extra.append({"donor":r["donor"],"target":r["target"],"closure_endpoint_chain":chain})
    donor=verified_rows(ROOT.parent,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    by=defaultdict(dict)
    for r in donor:
        by[r["repo"]][r["index"]]=r["id"]
    result=[]
    for r in donor:
        mask=sum(1<<j for j,k in by[r["repo"]].items() if refined.get((k,r["id"]))=="yes")
        result.append([r["repo"],r["method"],r["run"],r["id"],bool(mask&r["edge_mask"]),bool(mask&r["seen_mask"])])
    out={"refined_pairs":extra,"pair_counts":dict(Counter(refined.values())),"bounds":result}
    if verify:
        old=read_json(ROOT/"commit-receipt.json")
        # A cache produced by a smaller seed set may have fewer extra commits but certify the identical path.
        assert all(receipt[k]==old[k] for k in receipt if k!="types_in_source_cache")
        assert out==read_json(ROOT/"refined.json")
    else:
        assert where is not None
        (ROOT/"commit-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
        (ROOT/"refined.json").write_text(json.dumps(out,separators=(",",":"))+"\n",encoding="utf-8")
    print("Verified",len(path)-1,"direct Git parent links giving",len(extra),"formerly unknown ancestor pairs;",out["pair_counts"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    p.add_argument("--git-dir",type=Path,help="Optionally hash-check complete commit objects in a pre-existing treeless cache")
    a=p.parse_args()
    refine(a.git_dir,a.verify)
