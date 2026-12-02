"""Independent ordered-list check, transfer and paired timing for normalized keys."""
import argparse
from itertools import permutations
from pathlib import Path
import random
from statistics import median
import sys
from time import perf_counter_ns
from reduce import answers
from shapes import cap, clear, indices, normalized, original, separate, two_level

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"timeline"))
from bench import load, observations, store
from service import full

METHODS={"cap":cap,"direct":original,"normalized":normalized,"two_level":two_level}
SEED=670256


def exhaustive():
    ncases=changed=0
    first=None
    for m in range(7):
        movable=list(range(1,m+1))
        choices=[()] + [(p,) for p in movable]+list(permutations(movable,2))
        for s in choices:
            for a in choices:
                for depths in ((1,),(2,),(3,),(1,3,5)):
                    left=normalized(m,0,s,a,depths)
                    assert left==original(m,0,s,a,depths)
                    part=separate(m,0,s,a,depths)
                    errors=[]
                    for k in depths:
                        for mask in range(4):
                            base=full((0,m,0,s if mask&1 else (),a if mask&2 else ()),k)
                            out=full((0,m,0,left[0] if mask&1 else (),left[1] if mask&2 else ()),k)
                            alone=full((0,m,0,part[0] if mask&1 else (),part[1] if mask&2 else ()),k)
                            assert out==base
                            if alone!=base:
                                errors.append((k,mask))
                    if errors:
                        changed+=1
                        if first is None:
                            first=dict(n=m,search=s,imports=a,depths=depths,separate=part,errors=errors)
                    ncases+=1
    return dict(cases=ncases,independent_source_failures=changed,example=first)


def apply(method,inputs,depths):
    return [method(n,h,s,a,depths) for n,h,s,a in inputs]


def main(verify):
    raw=load(HERE/"shape-times.json.gz") if verify else {}
    summary={}
    for cohort in ("R67","R65"):
        for fresh in (True,False):
            groups,_=observations(cohort,fresh)
            inputs=[row[2:] for group in groups for row in group]
            for depths in ((3,),(1,3,5)):
                name=f"{cohort}-{'fresh' if fresh else 'stale'}-"+'_'.join(map(str,depths))
                clear()
                oracle=apply(original,inputs,depths)
                clear()
                assert apply(normalized,inputs,depths)==oracle
                cache=indices.cache_info()
                zero=sum(min(max(depths),n)<=h for n,h,_,_ in inputs)
                assert cache.hits+cache.misses+zero==len(inputs)
                clear()
                alone=apply(separate,inputs,depths)
                bad=0
                first=None
                for index,((n,h,s,a),part) in enumerate(zip(inputs,alone,strict=True)):
                    if answers(n,h,s,a,depths,(0,1,2,3))!=answers(n,h,*part,depths,(0,1,2,3)):
                        bad+=1
                        if first is None:
                            first=dict(index=index,pool=n,keep=h,search=s,imports=a,independent=part)
                if not verify:
                    gen=random.Random(SEED)
                    series=[]
                    for _ in range(15):
                        methods=list(METHODS)
                        gen.shuffle(methods)
                        block={}
                        for mode in methods:
                            cold=warm=0
                            for __ in range(3):
                                clear()
                                start=perf_counter_ns()
                                values=apply(METHODS[mode],inputs,depths)
                                after=perf_counter_ns()
                                warmed=apply(METHODS[mode],inputs,depths)
                                end=perf_counter_ns()
                                cold+=after-start
                                warm+=end-after
                                assert warmed==values
                                if mode!="cap":
                                    assert values==oracle
                            block[mode]=[cold/3e6,warm/3e6]
                        series.append(block)
                    raw[name]=series
                series=raw[name]
                ratios=[b["two_level"][0]/b["direct"][0] for b in series]
                rng=random.Random(SEED+1)
                bounds=sorted(median(rng.choices(ratios,k=15)) for _ in range(10000))
                summary[name]=dict(states=len(inputs),distinct_absolute=len(set(inputs)),normalized_cache_keys=cache.misses,
                                   signature_hits=cache.hits,protected_without_lookup=zero,
                                   independent_source_inexact_steps=bad,first_error=first,
                                   times_ms={m:[median(b[m][i] for b in series) for i in (0,1)] for m in METHODS},
                                   paired_cold_ratio=median(ratios),ratio_ci95=[bounds[249],bounds[9749]])
    summary["exhaustive"]=exhaustive()
    if verify:
        import json
        assert json.loads(json.dumps(summary))==load(HERE/"shape-results.json")
    else:
        store(HERE/"shape-results.json",summary)
        store(HERE/"shape-times.json.gz",raw)
    print("Normalized and exhaustive selectors agree; measured joint-response counterexamples.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify",action="store_true")
    main(p.parse_args().verify)
