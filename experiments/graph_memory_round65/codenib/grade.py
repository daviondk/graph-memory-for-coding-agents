"""Grade sealed shortlist permutations retaining original CodeNib tail and the official denominator per query."""
import itertools
import random
from collections import Counter,defaultdict
from math import floor
from statistics import mean
from collect import DISPATCH,EXP,HERE,digest,read,write
from predict import RULES

MEASURES=("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5","MRR")
NATIVE=("Recall@5","Recall@10","Recall@20","MRR")
PAIRS=(("path_history_content","native"),("path_history_content","path_history"),("path_history_content","placebo"),("path_history_content","native_content"),
       ("native_content","native"),("restricted_content","restricted"),("restricted_content","native"),("path_history","native"))
SEED=650642

def score(order,y):
    idx={v+1:i for i,v in enumerate(order,1)}
    positions=sorted(idx.get(r,r) for r in y["original_ranks"])
    gold=y["gold_size"]
    return {**{"Recall@"+str(k):sum(p<=k for p in positions)/gold for k in (1,5,10,20)},
            "MRR":1/positions[0] if positions else 0,"Hit@5":int(bool(positions and positions[0]<=5))}


def ceiling(order,locked,witness,y):
    # Oracle knows which of the allowed witnesses hits. It may decline either slot.
    gold={r-1 for r in y["original_ranks"] if r<=20}
    mobile=[p for p in order if p not in locked]
    allowed=[p for p in mobile[1:] if p in witness and p in gold]
    choices=[c for k in range(min(2,len(allowed))+1) for c in itertools.combinations(allowed,k)]
    hi=0
    for picks in choices:
        stream=iter(mobile[:1]+list(picks)+[p for p in mobile[1:] if p not in picks])
        trial=[p if p in locked else next(stream) for p in order]
        hi=max(hi,len(set(trial[:5])&gold))
    return hi/y["gold_size"]


def resamples(names):
    gen=random.Random(SEED)
    return [Counter(gen.choices(names,k=len(names))) for _ in range(10000)]


def effect(ids,rows,a,b,metric,bootstrap):
    dx={q:rows[q]["scores"][a][metric]-rows[q]["scores"][b][metric] for q in ids}
    groups=defaultdict(list)
    for q,d in dx.items():
        groups[rows[q]["repo"]].append(d)
    means={k:mean(v) for k,v in groups.items()}
    result=dict(delta_query=mean(dx.values()),delta_repo=mean(means.values()),
                wins=sum(d>0 for d in dx.values()),losses=sum(d<0 for d in dx.values()),ties=sum(d==0 for d in dx.values()),by_repo=means)
    if bootstrap:
        sums={k:sum(v) for k,v in groups.items()}; sizes={k:len(v) for k,v in groups.items()}
        rd=sorted(sum(w*means[k] for k,w in wt.items())/len(groups) for wt in bootstrap)
        qd=sorted(sum(w*sums[k] for k,w in wt.items())/sum(w*sizes[k] for k,w in wt.items()) for wt in bootstrap)
        def interval(v):
            out=[]
            for p in (.025,.975):
                at=p*(len(v)-1);i=floor(at)
                out.append(v[i]+(at-i)*(v[min(i+1,len(v)-1)]-v[i]))
            return out
        result.update(query_ci95=interval(qd),repo_ci95=interval(rd))
    return result


def summarize(rows,ids,boot):
    counts=Counter()
    for q in ids:
        counts.update(rows[q]["coverage"])
    means={m:{v:mean(rows[q]["scores"][m][v] for q in ids) for v in MEASURES} for m in RULES}
    effects={a+"_minus_"+b:{m:effect(ids,rows,a,b,m,boot) for m in ("Recall@5","Recall@10")} for a,b in PAIRS}
    return dict(n=len(ids),metrics=means,comparisons=effects,coverage=dict(counts),
                witness_oracle_R5=mean(rows[q]["oracle_R5"] for q in ids))


def grade(tag,source):
    from pathlib import PurePosixPath
    x=read(DISPATCH/(tag+"-inputs.json.gz"));truth=read(DISPATCH/(tag+"-truth.json.gz"))
    historic=read(DISPATCH/(tag+"-graded.json.gz"));ranks=read(HERE/(tag+"-ranks.json.gz"))
    assignment={q:("dev" if bytes.fromhex(digest(q.encode()))[0]%2==0 else "heldout") for q in x}
    official_split=read(EXP/"graph_memory_round63/codenib/labels.json.gz")["observations"]
    assert all(assignment[q]==official_split[q]["split"] for q in x)
    rows={};max_error=0.;native_checks=0
    for q,r in x.items():
        o=ranks[q];orders=o["orders"];y=truth[q];scores={m:score(s,y) for m,s in orders.items()}
        for k in NATIVE:
            err=abs(scores["native"][k]-y["official"][k]); assert err<=1e-6
            max_error=max(max_error,err);native_checks+=1
        for new,old in (("native","native"),("history","history"),("path_history","unrestricted"),("restricted","restricted")):
            assert scores[new]==historic[q][old]
        assert len({s["Recall@20"] for s in scores.values()})==1
        sk=source["queries"][q];rec=source["receipts"].get(sk,{})
        edge=set(o["matched"]);locked=set(o["locked"]);mobile=[i for i in orders["path_history"] if i not in locked]
        original5=set(orders["path_history"][:5])
        gold={k-1 for k in y["original_ranks"] if k<=20}
        reachable=(edge & set(mobile[1:]))
        pick=o["selected"]["path_history_content"]
        cov=dict(has_anchor=int(bool(r["anchors"])),source_success=int(rec.get("status")=="ok"),bytes=rec.get("bytes",0),
                 has_match=int(bool(edge)),has_mobile_match=int(bool(reachable)),selected=len(pick),placebo_selected=len(o["selected"]["placebo"]),
                 matched_pairs=len(edge),eligible_pairs=len(reachable),matched_gold_pairs=len(edge&gold),eligible_gold_pairs=len(reachable&gold),
                 eligible_gold_outside5=len((reachable&gold)-original5),changed_top5_order=int(orders["path_history"][:5]!=orders["path_history_content"][:5]),
                 changed_top5_set=int(original5!=set(orders["path_history_content"][:5])),total_gold=y["gold_size"],in20_gold=len(gold))
        rows[q]=dict(repo=r["repo"],kind=r["kind"],split=assignment[q],language=rec.get("extension","none"),
                     status=rec.get("status","no_anchor"),scores=scores,coverage=cov,oracle_R5=ceiling(orders["path_history"],locked,edge,y))
    assert len(rows)==len(truth)==len(ranks)==345
    groups=defaultdict(list)
    for q,r in rows.items():
        for g in ("all","kind:"+r["kind"],"language:"+r["language"],"split:"+r["split"]):
            groups[g].append(q)
    draws=resamples(sorted({r["repo"] for r in rows.values()}))
    result=dict(n=len(rows),native_checks=native_checks,max_native_error=max_error,groups={g:summarize(rows,ids,draws if g=="all" else None) for g,ids in groups.items()})
    return rows,result


def main():
    seal=read(HERE/"seal.json");sources=read(HERE/"sources.json.gz")
    all_={}
    for tag in ("base4","base06"):
        assert seal["pools"][tag]["ranks_sha256"]==digest((HERE/(tag+"-ranks.json.gz")).read_bytes())
        rows,res=grade(tag,sources);all_[tag]=res;write(tag+"-graded.json.gz",rows)
    write("results.json.gz",all_)
    print("Validated aggregate:",[(tag,z["native_checks"],z["max_native_error"]) for tag,z in all_.items()])

if __name__=="__main__":
    main()
