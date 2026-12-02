"""Independent prefix replay computes posterior weights as products, with no mutable model state."""
from fractions import Fraction
from math import prod
from collections import Counter
from iofiles import EXP,HERE,read,store
from evaluate import paired

def unique(values):
    return list(dict.fromkeys(values))


def verify_episode(ep,pred):
    reads, lists = ep["rs"], ep["ss"]
    seen_targets = []
    steps = changes = 0
    for i,(start,_,target,_) in enumerate(reads):
        prev = reads[i-1][2] if i else None
        active = [(time,ps) for time,ps in lists if time<start]
        recent = [p for p in unique(r[2] for r in reversed(reads[:i])) if p!=prev]
        named = [p for p in unique(p for _,ps in reversed(active) for p in ps) if p!=prev]
        base = unique(recent+named)
        universe = base+[0]
        harmonic = sum((Fraction(1,j) for j in range(1,len(universe)+1)),Fraction(0))
        b = {p:Fraction(1,j)/harmonic for j,p in enumerate(universe,1)}
        # For a source with birth time u, past distinct observations after u are the only updates.
        # All shorter prefixes of this episode have already been independently reconstructed.
        expert_probs = {}
        for repeat,name in ((True,"keep"),(False,"drop")):
            weights,components = [],[]
            for u,ps in active[-16:]:
                # For symbols excluded by the current/seen rule the expert shares only background.
                seen = {r[2] for r in reads[:i] if r[0]>u}
                members = set(ps)-{prev} if repeat else set(ps)-seen-{prev}
                comp = {p:(b[p]+(Fraction(int(p in members),len(members))))/2 if members else b[p] for p in universe}
                evidence=[]
                assessed=set()
                for old_start,old_target,old_current,old_b in seen_targets:
                    if old_start<=u:
                        continue
                    if old_current is not None and old_target!=old_current:
                        others = set(ps)-{old_current} if repeat else set(ps)-{old_current}-assessed
                        category = old_target if old_target in old_b else 0
                        if others:
                            lik=(old_b[category]+Fraction(int(category in others),len(others)))/2
                            evidence.append(lik/old_b[category])
                    assessed.add(old_target)
                weights.append(prod(evidence,start=Fraction(1)))
                components.append(comp)
            for adap,prefix in ((False,"equal_"),(True,"updated_")):
                ws = weights if adap else [Fraction(1)] * len(weights)
                expert_probs[prefix+name] = {
                    p:sum((w*c[p] for w,c in zip(ws,components)),Fraction(0))/sum(ws) if ws else b[p]
                    for p in universe
                }
        expert_probs["background"]=b
        if prev is not None:
            decision=pred[str(start)]
            for arm,values in expert_probs.items():
                assert sum(values.values())==1
                assert decision["orders"][arm]==sorted(base,key=values.get,reverse=True)
                assert [float(values[p]) for p in universe]==decision["probabilities"][arm]
            assert decision["orders"]["mru"]==recent
            for n,arm in ((1,"last_mru"),(3,"three_mru")):
                past = [p for _,ps in reversed(active[-n:]) for p in ps if p!=prev]
                assert unique(past+recent)==decision["orders"][arm]
            steps+=1
            changes += target!=prev
        seen_targets.append((start,target,prev,b))
    return steps,changes


def hit(r,k):
    return int(0<r<=k)


def summaries():
    per=read(HERE/"per_read.json.gz")
    legacy=read(EXP/"graph_memory_round65/search/per-query.json.gz")
    by_episode=Counter()
    ref={p["q"]:p for p in legacy}
    primary=per["lite"]
    for row in primary:
        sid=row["key"].rsplit("/",1)[0]
        old=ref[f"{sid}/{by_episode[sid]}"]
        by_episode[sid]+=1
        for now,before in (("mru","recency"),("last_mru","last_list"),("three_mru","recent_union")):
            assert row["ranks"][now]==old["ranks"][before]
    outside=read(EXP/"graph_memory_round67/unseen/ranks.json.gz")
    keys={r["issue"]+"/"+r["actor"]+"/"+str(r["step"]):r for r in outside}
    assert set(keys)=={r["key"] for r in per["swe_agent"]}
    for r in per["swe_agent"]:
        orig=keys[r["key"]]
        for arm,rank in orig["ranks"].items():
            r["ranks"]["archive_"+arm]=rank
    comparisons={}
    for panel in ("lite","swe_agent"):
        episodes=per[panel]
        groups={"all":episodes,"novel":[e for e in episodes if e["novel"]],"repeat":[e for e in episodes if not e["novel"]]}
        methods=["mru","last_mru","three_mru","equal_drop","updated_drop"]
        if panel=="swe_agent":methods+=["archive_search","archive_combined","archive_base"]
        comparisons[panel]={name:{arm:paired(grp,"background",arm) for arm in methods} for name,grp in groups.items()}
    return dict(legacy_lite_ranks_verified=3*len(primary),matched_swe_agent_rows=len(keys),
                comparable_swe_agent_native={arm:sum(hit(r["ranks"][arm],3) for r in outside) for arm in ("base","combined","search")},
                background_controls=comparisons)


if __name__=="__main__":
    bank=read(HERE/"streams.json.gz")
    predictions=read(HERE/"predictions.json.gz")
    audit={}
    for panel,streams in bank.items():
        stats=[verify_episode(ep,predictions[panel][sid]) for sid,ep in streams.items()]
        audit[panel]={"opportunities":sum(a for a,b in stats),"distinct_targets":sum(b for a,b in stats)}
    print(audit)
    results=summaries()
    store(HERE/"audit.json",dict(replayed=audit,**results))
