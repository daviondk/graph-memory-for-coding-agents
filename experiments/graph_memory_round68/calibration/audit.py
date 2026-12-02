"""Verify train/test separation, stationary likelihoods and ranking from frozen coefficients."""
import argparse
from hashlib import sha256
from math import exp,fsum,isclose
from pathlib import Path
from forecast import HERE,EXP,TYPES,MODELS,dev,read,write,feature_set,np

def main(verify):
    dispatch=EXP/"graph_memory_round64/dispatch";x=read(dispatch/"base4-inputs.json.gz")
    W=read(HERE/"weights.json.gz");folds=W["folds"];rank=read(HERE/"ranks.json.gz")
    labels=read(HERE/"training-labels.json.gz");test=set(rank["base4"]);official=read(EXP/"graph_memory_round63/codenib/labels.json.gz")["observations"]
    assert set(labels)=={q for q in x if official[q]["split"]=="dev"}
    assert test=={q for q in x if official[q]["split"]=="heldout"} and not test&set(labels)
    xx={q:feature_set(q,x[q]) for q in labels}
    nfold=0;worst=0.
    for repo,f in folds.items():
        roster=f["training"]
        assert set(roster["eligible"])=={q for q in labels if x[q]["repo"]!=repo}
        assert set(roster["eligible"])==set(roster["excluded"])|set(roster["fitted"])
        assert not test&set(roster["eligible"])
        for m in MODELS:
            w=np.asarray(f[m]["theta"]);gradient=w.copy();npairs=0
            for q in roster["eligible"]:
                row=xx[q];ids=row["indices"];A=row["features"][m];base=row["prior"]
                pairs=[(i,j) for i in range(len(ids)) for j in range(len(ids)) if ids[i] in labels[q] and ids[j] not in labels[q]]
                if not pairs:
                    assert q in roster["excluded"]
                    continue
                assert q in roster["fitted"]
                npairs+=len(pairs)
                scores=A@w+base
                for i,j in pairs:
                    gradient-=(A[i]-A[j])/(1+exp(float(scores[i]-scores[j])))/len(pairs)
            val=max(map(abs,gradient))
            assert npairs==f[m]["stats"]["pair_count"] and val<1e-7
            worst=max(worst,val);nfold+=1
    pools=read(EXP/"graph_memory_round67/admission/oko-inputs.json.gz")
    pools.update({k:read(dispatch/(k+"-inputs.json.gz")) for k in ("base4","base06")})
    count=0;locked_checks=0
    for tag,panel in pools.items():
        for q in test:
            row=dict(panel[q],kind=x[q]["kind"]);fx=feature_set(q,row);mobile=fx["indices"]
            for m in MODELS:
                theta=folds[row["repo"]][m]["theta"]
                scores={i:float(fx["prior"][j])+fsum(a*b for a,b in zip(theta,fx["features"][m][j])) for j,i in enumerate(mobile)}
                order=rank[tag][q]["orders"][m]
                assert sorted(order)==list(range(20))
                for i in set(range(20))-set(mobile):
                    assert order[i]==i
                    locked_checks+=1
                assigned=[v for v in order if v in scores]
                for a,b in zip(assigned,assigned[1:]):
                    assert scores[a]>=scores[b]-1e-12
                count+=1
    result=dict(dev=len(labels),test=len(test),overlap=0,fitted_models=nfold,peak_independent_gradient=worst,
                all_folds_exclude_test_repos=True,learned_rankings_verified=count,anchor_slots_verified=locked_checks)
    file=HERE/"audit.json"
    if verify:
        ref=read(file)
        for k,v in result.items():
            assert isclose(v,ref[k],rel_tol=1e-10,abs_tol=1e-12) if isinstance(v,float) else v==ref[k]
    else:
        write(file,result)
    print(result)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
