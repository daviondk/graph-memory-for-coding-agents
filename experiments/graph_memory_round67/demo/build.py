"""Construct both browser panels from verified base paths, original rankings and observed next opens."""
import argparse
import gzip
import json
import sys
from pathlib import Path
from statistics import mean

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
OLD=EXP/"graph_memory_round65"
NEW=HERE.parent/"unseen"
sys.path.insert(0,str(NEW))
from inventory import CACHE,DEFAULT_CACHE,digest,packed,read

def old_rows():
    rep=OLD/"navigation/replication"
    combined=OLD/"combined"
    grades={r["q"]:r["ranks"] for r in read(combined/"external-grades.json.gz")}
    retention={r["q"]:r["ranks"] for r in read(combined/"external-retention-trials.json.gz")}
    fresh=read(combined/"external-predictions.json.gz")
    stale=read(combined/"external-stale.json.gz")
    aliases=read(DEFAULT_CACHE/"replication/off_catalog_paths.json.gz")
    labels={(l["issue"],l["actor"],l["source_step"]):l for l in read(rep/"labels.json.gz")}
    with gzip.open(rep/"predictions.jsonl.gz","rt") as file:
        for line in file:
            item=json.loads(line)
            q,actor,step=item["issue"],item["actor"],item["source_step"]
            lab=labels[q,actor,step]
            key=f"{q}/{actor}/{lab['target_step']}"
            p=fresh[key];old=stale[key]
            visited=item["seen"]
            vi=set(visited)
            order=visited+[x for x in item["path"] if x not in vi]
            truth=dict(grades[key],stale_search=retention[key]["stale_search"],stale_combined=retention[key]["stale"])
            yield dict(issue=q,actor=actor,repo=item["repo"],base=item["base"],source=step,target_step=lab["target_step"],anchor=item["anchor"],
                target=lab["target"],novel=lab["novel"],order=order,keep=p["keep"],seen=len(visited),search=p["search"],stale=old["search"],
                imports=p["imports"],fake=p["fake"],alias=aliases[q+"/"+actor],truth=truth)


def new_rows():
    grades=read(NEW/"ranks.json.gz")
    forecasts=read(NEW/"forecasts.json.gz")
    states=read(NEW/"states.json.gz")
    observed=read(NEW/"observed.json.gz")
    extra=read(HERE/"extra_paths.json.gz")
    roster=read(NEW/"cohort.json")["tasks"]
    for row in grades:
        q,actor=row["issue"],row["actor"]
        key=q+"/"+actor
        cur,search,stale=forecasts[key][str(row["step"])]
        order,keep,imports,fake,seen=states[key][str(cur)]
        windows={s:y for s,_,y in observed[key]}
        yield dict(issue=q,actor=actor,repo=row["repo"],base=roster[q]["base"],source=cur,target_step=row["step"],
            anchor=windows[cur],target=windows[row["step"]],novel=row["novel"],order=order,keep=keep,seen=seen,
            search=search,stale=stale,imports=imports,fake=fake,alias=extra.get(key,{}),truth=row["ranks"])


MODES=dict(base=("off","off"),imports=("off","real"),search=("fresh","off"),combined=("fresh","real"),placebo=("fresh","fake"),
           stale_search=("retained","off"),stale_combined=("retained","real"))
def panel(kind,rows,catfile,cache):
    receipts={c["base"]:c["bytes_sha256"] for rep in read(catfile) for c in rep["catalogs"]}
    catalog={};names={};expected={};cases=[]
    for r in rows:
        sha=r["base"]
        if sha not in catalog:
            blob=(cache/(sha+".paths.gz")).read_bytes()
            assert digest(blob)==receipts[sha]
            catalog[sha]=json.loads(gzip.decompress(blob))
        paths=catalog[sha];base=r["order"]
        def fid(i):
            name=paths[i] if i<len(paths) else r["alias"][str(i)]
            return names.setdefault(name,len(names))
        key=f"{r['issue']}/{r['actor']}/{r['target_step']}"
        def hints(prop):
            return [[ix,fid(base[ix-1])] for ix in prop]
        target=r["target"]
        rank=base.index(target)+1 if target in base else 0
        assert rank==r["truth"]["base"]
        c=dict(key=key,issue=r["issue"],actor=r["actor"],repo=r["repo"],sourceStep=r["source"],targetStep=r["target_step"],
            source=fid(r["anchor"]),target=fid(target),targetRank=rank,novel=r["novel"],seen=r["seen"],pool=len(base),keep=r["keep"],
            base=[fid(p) for p in base[:8]],fresh=hints(r["search"]),retained=hints(r["stale"]),real=hints(r["imports"]),fake=hints(r["fake"]))
        trial={}
        for smode,search in (("off",[]),("fresh",r["search"]),("retained",r["stale"])):
            for imode,imports in (("off",[]),("real",r["imports"]),("fake",r["fake"])):
                promoted=list(dict.fromkeys(search+imports))[:2]
                lift=[base[o-1] for o in promoted]
                k=r["keep"]
                permutation=base[:k]+lift+[p for p in base[k:] if p not in lift]
                result=permutation.index(target)+1 if target in permutation else 0
                trial[smode+"_"+imode]=dict(rank=result,firstFive=[fid(t) for t in permutation[:5]])
        for name,(s,i) in MODES.items():
            assert trial[s+"_"+i]["rank"]==r["truth"][name],(key,name)
        expected[key]=trial
        cases.append(c)
    cases.sort(key=lambda c:(c["repo"],c["issue"],c["actor"],c["targetStep"]))
    def hit(c,s,i):
        return 0<expected[c["key"]][s+"_"+i]["rank"]<=3
    def example(name,fn):
        return [name,next(c["key"] for c in cases if fn(c))]
    if kind=="old":
        ex=example("Import covers a search miss",lambda c:hit(c,"fresh","real") and not hit(c,"fresh","off"))
    else:
        ex=example("Import displaces the next open",lambda c:hit(c,"fresh","off") and not hit(c,"fresh","real"))
    examples=[ex,example("Search finds the next open",lambda c:hit(c,"fresh","off") and not hit(c,"off","off")),
              example("Next open outside the pool",lambda c:c["targetRank"]==0)]
    return dict(paths=list(names),cases=cases,examples=examples),expected


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    old,a=panel("old",old_rows(),OLD/"navigation/replication/catalogs.json.gz",DEFAULT_CACHE/"replication")
    new,b=panel("new",new_rows(),NEW/"catalogs.json.gz",CACHE)
    assert (len(a),len(b))==(179,175) and set(a).isdisjoint(b)
    storage=read(HERE.parent/"timeline/results.json")["R67-fresh"]
    new["timeline"]=dict(forecasts=storage["states"],traces=storage["trajectories_with_forecast"],
        versions=storage["costs"]["whole"]["rows"],bytes=storage["costs"]["whole"]["database_bytes"],
        snapshotBytes=storage["costs"]["snapshots"]["database_bytes"])
    storage_modes=read(HERE.parent/"projection/results.json.gz")["R67-fresh-3"]
    ex=storage_modes["joint_only"]["first_example"]
    streams=read(NEW/"forecasts.json.gz")
    key=sorted(k for k,v in streams.items() if v)[ex["trajectory_index"]]
    state,search,_=streams[key][str(ex["step"])]
    order,keep,imports,_,_=read(NEW/"states.json.gz")[key][str(state)]
    assert [state,len(order),keep,search,imports]==[ex["source"],ex["pool"],ex["keep"],ex["search"],ex["imports"]]
    sys.path.insert(0,str(HERE.parent/"projection"))
    from reduce import valid
    exact=valid(len(order),keep,tuple(search),tuple(imports),(3,),(0,1,2,3))
    assert exact[0]==(tuple(search),tuple(imports))
    new["counterfactual"]=dict(example=ex,trajectory=key,full=storage_modes["full"]["entries"],
        complete=storage_modes["local"]["entries"],joint=storage_modes["joint_only"]["entries"],
        mismatches=storage_modes["joint_only"]["inexact_steps"],states=storage_modes["joint_only"]["states"])
    data={"old":old,"new":new}
    txt=json.dumps(data,ensure_ascii=True,sort_keys=True,separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    tpl=(HERE/"page.tpl").read_text(encoding="utf-8-sig")
    assert tpl.count("/* DATA */")==1
    blobs={"navigation.html":tpl.replace("/* DATA */",txt).encode(),"expected.json.gz":packed({"old":a,"new":b})}
    for name,payload in blobs.items():
        path=HERE/name
        if args.verify:
            assert path.read_bytes()==payload
        else:
            path.write_bytes(payload)
    print("Panels",len(a),len(b),"; expected path and rank checks",9*(len(a)+len(b)))

if __name__=="__main__":
    main()
