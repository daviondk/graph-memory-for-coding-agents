"""Grade only after the outcome-blind ranking seal; cases with empty history remain failures."""
import random
from collections import Counter,defaultdict
from statistics import mean
from cohort import HERE,RELEASES,read,save,sha


def intervals(cases):
    blocks=defaultdict(list)
    for r in cases:
        blocks[r["id"]].append(int(0<r["all"]<=3)-int(0<r["recent"]<=3))
    if not blocks:
        return None
    bb=[(len(v),sum(v)) for _,v in sorted(blocks.items())]
    rng=random.Random(72017)
    samples=[]
    for _ in range(10000):
        s=rng.choices(bb,k=len(bb))
        samples.append(sum(v for _,v in s)/sum(n for n,v in s))
    samples.sort()
    def q(p):
        z=p*(len(samples)-1)
        n=int(z)
        return samples[n]+(z-n)*(samples[n+1]-samples[n])
    d=[x for v in blocks.values() for x in v]
    return dict(delta=mean(d),ci=[q(.025),q(.975)],wins=sum(x>0 for x in d),losses=sum(x<0 for x in d),ties=d.count(0),tasks=len(blocks))


def rank(order,f):
    return order.index(f)+1 if f in order else 0


def main():
    seal=read(HERE/"prediction-seal.json")
    assert all(sha((HERE/n).read_bytes())==v for n,v in seal.items())
    truth=read(HERE/"closed-labels.json.gz")
    info={r["id"]:r for r in read(HERE/"structure.json.gz")}
    sources={r["id"]:r for r in read(HERE/"projection.json.gz")}
    roster=read(HERE/"cohort.json")["roster"]
    cases=[]
    for p in read(HERE/"prefix-predictions.json.gz"):
        target=truth[p["id"]].get(str(p["node"]))
        if target is None:
            continue
        kind,f=target
        cases.append(dict(id=p["id"],node=p["node"],parent=p["parent"],kind=kind,label=f,
                          release=info[p["id"]]["release"],all=rank(p["all"],f),recent=rank(p["recent"],f),
                          has_history=bool(p["all"]),observations=len(p["sources"])))
    save(HERE/"per-action.json.gz",cases)
    report={}
    for rel in (*RELEASES,"pooled"):
        rr=[r for r in roster if rel in ("pooled",r["release"])]
        subset=[info[r["id"]] for r in rr if r["id"] in info]
        unit={r["id"] for r in subset}
        cc=[z for z in cases if z["id"] in unit]
        leaf=[l for r in subset for l in r["leaves"]]
        branching=[r for r in subset if r["branchpoints"]]
        cstats=Counter()
        for r in subset:
            cstats.update(sources[r["id"]]["stats"])
        summary={}
        for m in ("all","recent"):
            ranks=[z[m] for z in cc]
            summary[m]=dict(hit1=ranks.count(1),hit3=sum(0<i<=3 for i in ranks),mrr=mean(1/i if i else 0 for i in ranks) if ranks else None)
        report[rel]=dict(selected=len(rr),parsed=len(subset),rooted_records=sum(bool(r["rooted"]) for r in subset),branching_records=len(branching),
            branchpoints=sum(len(r["branchpoints"]) for r in subset),nodes=sum(r["nodes"] for r in subset),
            rooted=sum(r["rooted"] for r in subset),parent_edges=sum(r["edges"] for r in subset),leaves=len(leaf),
            roots=sum(len(r["roots"]) for r in subset),invalid=sum(sum(r["invalid"].values()) for r in subset),
            leaves_changed_top3=sum(l["own"]!=l["flat"] for l in leaf),leaves_with_foreign=sum(bool(l["foreign"]) for l in leaf),
            n_foreign=sum(len(l["foreign"]) for l in leaf),n_mixed=sum(len(l["mixed"]) for l in leaf),
            observations=sum(len(r["source_nodes"]) for r in subset),source_sessions=sum(bool(r["source_nodes"]) for r in subset),
            extraction=cstats,action_n=len(cc),action_type=dict(Counter(c["kind"] for c in cc)),actions_with_prior=sum(c["has_history"] for c in cc),
            actions_with_gold_prior=sum(bool(c["all"]) for c in cc),scored_tasks=len({c["id"] for c in cc}),metrics=summary,contrast=intervals(cc))
    save(HERE/"results.json",report)
    for k,v in report.items():
        print(k,{a:v[a] for a in ("selected","branching_records","nodes","leaves","observations","action_n","actions_with_prior","actions_with_gold_prior","metrics","contrast")})


if __name__=="__main__":
    main()
