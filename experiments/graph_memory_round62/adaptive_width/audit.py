"""Independent, byte-for-byte Git oracle; holdout selector and native fixed-width sensitivity."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round61/frontier_buffer"))
from audit_buffer import explain,frame,varint
PANELS={"r60":"graph_memory_round60/panel","r59":"graph_memory_round59/holdout",
        "replication":"graph_memory_round57/replication","seed_pair":"graph_memory_round57/seed_pair"}
WIDTHS=(8,12,16)


def read(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--external",type=Path)
    parser.add_argument("--out",type=Path,default=HERE)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    base=args.out.resolve()
    data=read(base/"runs.json.gz")
    report=read(base/"results.json")
    sources={"external":args.external} if args.external else {g:EXP/d/"events.json.gz" for g,d in PANELS.items()}
    oracle={}
    for g,path in sources.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest()==data["sources"][g]
        for repo,stream in read(path).items():
            oracle[g,repo]=explain(stream)
    counts=Counter()
    for key,c in data["cases"].items():
        g,cap,arm,repo=key.split("/",3)
        rows,rank_sha=oracle[g,repo]
        assert c["ranks"]==rank_sha
        total=0
        for r,(t,f,_,packets,sql) in zip(c["rows"],rows,strict=True):
            assert [t,f]==r[:2]
            assert 0<=r[5]<=int(cap) and 0<=r[10]<=int(cap)
            if r[8]:
                req=frame(5,varint(f+1)+bytes([r[3]]))
                res=packets[r[3]]
                assert req.hex()==r[8] and res.hex()==r[9] and tuple(r[11:13])==sql
                counts["rpc"]+=1
                total+=len(req)+len(res)
            else:
                assert r[9]=="" and r[2].startswith("local")
            counts["query_positions"]+=1
        assert report["projects"][key]["wire"]==total
        counts["cases"]+=1
    # Build both selectors using only the archived R62 fixed arms from old histories.
    old=read(HERE/"runs.json.gz")["cases"] if args.external else data["cases"]
    def pick(cap,repo,native):
        sums=Counter({w:0 for w in WIDTHS})
        for key,c in old.items():
            group,k,arm,name=key.split("/",3)
            if name==repo or k!=cap or not arm.startswith("fixed"):
                continue
            w=int(arm[5:])
            for r in c["rows"]:
                sums[w]+=(len(r[8])+len(r[9]))//2-int(native and bool(r[8]))
        return min(WIDTHS,key=lambda w:sums[w])
    native_metrics={}
    equal_metrics={}
    examples={}
    for key,c in data["cases"].items():
        g,cap,arm,repo=key.split("/",3)
        if arm!="adaptive":
            continue
        label=g+"/"+cap
        choice=pick(cap,repo,False)
        native=pick(cap,repo,True)
        results=report["projects"]
        subset=results[key]
        eqref=results[f"{g}/{cap}/fixed{choice}/{repo}"]
        assert subset["repo_out"]["chosen"]==f"fixed{choice}"
        assert eqref["wire"]==subset["repo_out"]["baseline"]
        native_rows=results[f"{g}/{cap}/fixed{native}/{repo}"]
        fixed_wire=native_rows["wire"]-native_rows["calls"]
        strongest=min(results[f"{g}/{cap}/fixed{x}/{repo}"]["wire"]-results[f"{g}/{cap}/fixed{x}/{repo}"]["calls"] for x in WIDTHS)
        native_metrics.setdefault(label,Counter()).update(
            adaptive=subset["wire"],native_fixed_project_out=fixed_wire,native_hindsight_project=strongest,
            difference=subset["wire"]-fixed_wire)
        equal_metrics.setdefault(label,Counter()).update(
            adaptive=subset["wire"],fixed_project_out=eqref["wire"],difference=subset["wire"]-eqref["wire"])
        examples[key]=dict(selected_equal=choice,selected_native=native,adaptive=subset["wire"],
                           equal_fixed=eqref["wire"],native_fixed=fixed_wire)
    out={"checks":dict(counts),"native_fixed":native_metrics,"equal_wire":equal_metrics,
         "projects":examples,"sha256_archive":hashlib.sha256((base/"runs.json.gz").read_bytes()).hexdigest()}
    dest=base/"audit.json"
    if args.verify:
        assert read(dest)==out
    else:
        dest.write_text(json.dumps(out,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(dict(counts),"native-width control:",{g:c["difference"] for g,c in native_metrics.items()})


if __name__=="__main__":
    main()
