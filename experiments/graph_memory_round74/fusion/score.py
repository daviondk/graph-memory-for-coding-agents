"""Grade sealed predictions on the same filtered old-side patch paths as sota_round/prior_files."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

HERE=Path(__file__).resolve().parent
SOTA=HERE.parents[1]/"sota_round"
DEFAULT=Path("D:/CodexResearch/x20-official-vibe/VibeMemBench")
MODES=("one","fill","sources","cards")

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def write(path,value,verify):
    raw=(json.dumps(value,ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode()
    if verify:assert path.read_bytes()==raw,path.name
    else:path.write_bytes(raw)

def quantile(values,p):
    ix=(len(values)-1)*p;lo=int(ix)
    return values[lo]+(ix-lo)*(values[min(lo+1,len(values)-1)]-values[lo])

def contrast(rows,arm,ref):
    clusters=defaultdict(list)
    for r in rows:clusters[r["repo"]].append(int(r["m"][arm]["hit"])-int(r["m"][ref]["hit"]))
    parts=[(sum(v),len(v)) for _,v in sorted(clusters.items())]
    rng=random.Random(7401);sample=[]
    for _ in range(20000):
        picked=rng.choices(parts,k=len(parts))
        sample.append(100*sum(x for x,n in picked)/sum(n for x,n in picked))
    sample.sort();ds=[d for group in clusters.values() for d in group]
    return dict(wins=ds.count(1),losses=ds.count(-1),ties=ds.count(0),delta_pp=100*sum(ds)/len(ds),
        ci95_pp=[quantile(sample,.025),quantile(sample,.975)])

def score(base,verify):
    # Load just the original production-path filter. The original evaluate.py would grade its own data at import.
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(base/"scripts")]
    from policy import valid
    import polars as pl
    predictions_path=HERE/"predictions.json"; target_path=base/"benchmark/test.parquet"
    predictions=json.loads(predictions_path.read_bytes())
    # No evaluator outcome or test patch is needed. This is path localization.
    target={}
    table=pl.scan_parquet(target_path).select("instance_id","repo","patch").collect()
    for iid,repo,patch in table.iter_rows():
        gold=set()
        for line in patch.splitlines():
            if line.startswith("--- "):
                key=line[4:].split("\t")[0].removeprefix("a/")
                if valid(key):gold.add(key)
        target[iid]=(repo,gold)
    assert len(predictions)==len(target)==111 and {r["id"] for r in predictions}==set(target)
    assert len({p for p,g in target.values()})==90 and sum(len(g) for _,g in target.values())==173
    rows=[]
    for v in predictions:
        iid=v["id"];repo,gold=target[iid];assert v["repo"]==repo
        modes=v["arms"];pool=v["pooled"]
        assert len(pool)==len(set(pool)) and all(valid(p) for p in pool)
        assert set(modes)==set(MODES)
        assert all(len(a)==len(set(a)) and len(a)<=3 and set(a)<=set(pool) for a in modes.values())
        assert all(modes[m][:1]==modes["fill"][:1] and len(modes[m])==min(3,len(pool)) for m in ("sources","cards"))
        assert modes["fill"]==pool[:3]
        src=v["sources"];cards=v["cards"]
        assert set(src)==set(cards)==set(pool)
        for f in pool:
            assert src[f] and len(src[f])==len(set(src[f])) and cards[f] and len(cards[f])==len(set(cards[f]))
            assert len(src[f])<=len(cards[f])
        info={}
        for m,a in modes.items():
            overlap=set(a)&gold
            info[m]=dict(hit=bool(overlap),found=len(overlap),slots=len(a))
        fill,sources=set(modes["fill"]),set(modes["sources"])
        common=fill&sources; head=modes["fill"][:1]
        cut=min(3,len(pool))
        best_fixed=len(set(head)&gold)+min(max(0,cut-len(head)),len((set(pool)-set(head))&gold))
        multi=[p for p in pool if len(src[p])>=2]
        rows.append(dict(id=iid,repo=repo,gold=len(gold),m=info,pool=len(pool),
            pool_gold=len(set(pool)&gold),fixed_best_hit=best_fixed>0,fixed_best_file_count=best_fixed,
            head_hit=bool(set(head)&gold),multi_source_pool=len(multi),multi_source_selected=len(set(multi)&sources),
            set_changed=fill!=sources,order_changed=modes["fill"]!=modes["sources"],
            common_gold=len(common&gold),symmetric_gold=len((fill^sources)&gold),
            fill_only_gold=len((fill-sources)&gold),sources_only_gold=len((sources-fill)&gold),
            both_novel_gold=bool((fill-sources)&gold and (sources-fill)&gold)))
    n=len(rows)
    stats={}
    for m in MODES:
        h=sum(r["m"][m]["hit"] for r in rows); f=sum(r["m"][m]["found"] for r in rows); sl=sum(r["m"][m]["slots"] for r in rows)
        stats[m]=dict(hit_tasks=h,n=n,hit3=h/n,found_files=f,total_gold=173,micro_recall=f/173,
                pointers=sl,nonempty=sum(r["m"][m]["slots"]>0 for r in rows))
    switched=[r for r in rows if r["set_changed"]]
    total=dict(n=n,repos=90,target_files=173,targets_with_labels=sum(bool(r["gold"]) for r in rows),
        methods=stats,pairing={m+"_vs_fill":contrast(rows,m,"fill") for m in ("sources","cards","one")},
        multi_source=dict(any_path_pool=sum(bool(r["multi_source_pool"]) for r in rows),
            any_path_selected_sources=sum(bool(r["multi_source_selected"]) for r in rows),n=n),
        ceiling=dict(total_pool_paths=sum(r["pool"] for r in rows),pool_target_files=sum(r["pool_gold"] for r in rows),
            whole_pool_hit_tasks=sum(bool(r["pool_gold"]) for r in rows),fixed_first_hit3_tasks=sum(r["fixed_best_hit"] for r in rows),
            fixed_first_max_files=sum(r["fixed_best_file_count"] for r in rows),fixed_first_hit1_tasks=sum(r["head_hit"] for r in rows),
            per_task_best_two_modes_hit3=sum(r["m"]["sources"]["hit"] or r["m"]["fill"]["hit"] for r in rows)),
        changed=dict(order=sum(r["order_changed"] for r in rows),sets=len(switched),structural_absolute_bound_pp=100*len(switched)/n,
            with_gold_in_symmetric_difference=sum(bool(r["symmetric_gold"]) for r in switched),
            with_shared_gold=sum(bool(r["common_gold"]) for r in switched),
            one_side_only_hit=sum(r["m"]["sources"]["hit"]!=r["m"]["fill"]["hit"] for r in switched),
            with_gold_in_symmetric_difference_but_hit_unchanged=sum(bool(r["symmetric_gold"]) and r["m"]["sources"]["hit"]==r["m"]["fill"]["hit"] for r in switched)),
        bootstrap=dict(reps=20000,seed=7401,unit="repository",estimator="pooled tasks; percentiles linearly interpolated"),
        fingerprints=dict(protocol=digest(HERE/"PROTOCOL_RU.md"),predictions=digest(predictions_path),
            policy=digest(SOTA/"prior_files/policy.py"),parquet=digest(target_path)))
    write(HERE/"per-task.json",rows,verify);write(HERE/"results.json",total,verify)
    print(json.dumps({k:total[k] for k in ("methods","pairing","ceiling","changed","multi_source")},indent=2))

if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--home",type=Path,default=DEFAULT);cli.add_argument("--verify",action="store_true")
    args=cli.parse_args();score(args.home,args.verify)
