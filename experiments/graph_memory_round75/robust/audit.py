"""Rebuild frozen forecasts independent of the consensus/index code. No grader import."""
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
from itertools import combinations, permutations, product
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R75=HERE.parent
R74=R75.parent/"graph_memory_round74"
CHECK=18


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def vote(worlds, counters=None):
    # Each file counts once per world. Fractions keep reciprocal ranks exact.
    baseline=worlds[0]
    candidates=set().union(*map(set,worlds))
    for row in worlds:
        assert len(row)==len(set(row)) and len(row)<=3
    counts={p:sum(p in world for world in worlds) for p in candidates}
    weighted={p:sum((Fraction(1,1+world.index(p)) for world in worlds if p in world),Fraction(0)) for p in candidates}
    def fields(p):
        return (-counts[p],-weighted[p],baseline.index(p) if p in baseline else len(baseline),p)
    ranked=sorted(candidates,key=fields)
    if counters is not None:
        for a,b in zip(ranked,ranked[1:]):
            ca,cb=fields(a),fields(b)
            level=next(i for i in range(4) if ca[i]!=cb[i])
            counters[("membership","reciprocal_rank","original_rank","lexical")[level]]+=1
    top=ranked[:3]
    def mass(files):
        return sum(len(set(files)&set(w)) for w in worlds)
    return top,dict(n_worlds=len(worlds),stable_mass=mass(top),base_mass=mass(baseline))


def assert_vote(row,worlds,id_of,c):
    rank,sums=vote(worlds,c)
    assert [id_of(p) for p in worlds[0]]==row["base"],row["id"]
    assert [id_of(p) for p in rank]==row["stable"],row["id"]
    assert all(row[k]==v for k,v in sums.items()),row["id"]
    return rank


def mixed(world, excluded):
    edits=defaultdict(list)
    for number,jaccard,names in world:
        if number!=excluded:
            for name in names:edits[name].append((number,jaccard))
    by_activity=lambda p:(-len(edits[p]),-edits[p][-1][0],p)
    freq=sorted(edits,key=by_activity)
    last_two=sorted(edits,key=lambda p:(-max(j for _,j in edits[p][-2:]),by_activity(p)))
    result=[]
    for ordering in (freq,last_two,freq):
        for item in ordering:
            if item not in result:
                result.append(item);break
    return result


def official(frozen):
    snap={s["id"]:s for s in read(R75/"withdraw/snapshots.json.gz")}
    saved={s["id"]:s for s in read(R75/"withdraw/predictions.json.gz")["rows"]}
    old={x["id"]:x for x in read(R74/"official/predictions.json.gz")["rows"]}
    assert len(frozen)==len(old)==111 and set(snap)==set(saved)
    n=Counter();ties=Counter()
    for row in frozen:
        iid=row["id"]
        assert old[iid]["arms"]["mix_fifo"]==row["base"]
        if iid in snap:
            s=snap[iid];names=s["paths"]
            scene=saved[iid]
            recs=[(pr,Fraction(*j),edits) for pr,j,edits in s["events"]]
            observed=[(None,scene["base"][2])]+[(w[0],w[1][2]) for w in scene["worlds"]]
            assert [v[0] for v in observed[1:]]==[v[0] for v in recs]
            assert all(pr<int(iid.rsplit("-",1)[1]) for pr,_,_ in recs)
            worlds=[]
            for removed,posted in observed:
                reproduced=mixed(recs,removed)
                assert reproduced==posted,(iid,removed)
                worlds.append(reproduced)
        else:
            names=[];worlds=[[]];n["empty_queries"]+=1
        assert_vote(row,worlds,lambda p:names[p],ties)
        n.update(queries=1,worlds=len(worlds),unchanged_rank=row["stable"]==row["base"],
                 unchanged_set=set(row["stable"])==set(row["base"]))
    return dict(counts=dict(n),adjacent_pairs_by_first_decisive_key=dict(ties))


def late(frozen):
    # Reuse the official field decoder, roster and benign ledger only. The ranking,
    # exclusions, consensus and tie arithmetic are all computed here by full replay.
    sys.path.insert(0,str(R75/"withdraw"))
    from project import BASE,SOTA,get_roster,first_user,extract,feedback
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(BASE/"scripts")]
    from policy import valid
    ledger=read(R74/"holdout/ledger.json.gz")["rows"]
    eligible={iid for _,iid,_,s in ledger if s=="submitted"}
    old={v[1]:v for v in read(R74/"holdout/predictions.json.gz")["rows"]}
    assert len(old)==len(frozen)==503 and set(old)=={r["id"] for r in frozen}
    statuses=Counter(s for _,iid,_,s in ledger if iid in old)
    assert statuses=={"submitted":476,"no-production":26,"unsubmitted":1}
    for row in frozen:assert row["base"]==old[row["id"]][4][3]
    sample={r["id"]:r for r in sorted(frozen,key=lambda r:sha256(("R75-robust-blind-audit/"+r["id"]).encode()).digest())[:CHECK]}
    selected_repos={r["repo"] for r in sample.values()}
    n=Counter();ties=Counter();inputs={}
    for repo,stream in sorted(get_roster(BASE)[0].items()):
        if repo not in selected_repos:continue
        end=max(pr for pr,iid,_,_,_ in stream if iid in sample)
        past=[]
        for pr,iid,rel,_,_ in stream:
            if pr>end:break
            if (pr>=end or iid not in eligible) and iid not in sample:continue
            source=BASE/"benchmark"/rel
            raw,st=first_user(source);assert st=="ok"
            words,st=extract(raw);assert st=="ok"
            terms=set(words)
            if iid in sample:
                assert repo==sample[iid]["repo"] and all(npr<pr for npr,_,_ in past)
                world=[(npr,Fraction(len(terms&vocab),len(terms|vocab)),files) for npr,vocab,files in past]
                worlds=[mixed(world,excluded) for excluded in [None]+[number for number,_,_ in past]]
                assert_vote(sample[iid],worlds,lambda p:sha256(p.encode()).hexdigest()[:16],ties)
                n.update(queries=1,worlds=len(worlds),unchanged_rank=sample[iid]["stable"]==sample[iid]["base"])
                inputs[iid]=len(past)
            if pr<end and iid in eligible:
                files,st=feedback(source,valid);assert st=="submitted" and files
                past.append((pr,terms,files))
    assert set(inputs)==set(sample)
    return dict(full_baselines=len(old),statuses=dict(statuses),raw_replay=dict(n),sources_per_sample=inputs,repositories=len(selected_repos),
                adjacent_pairs_by_first_decisive_key=dict(ties))


def synthetic():
    # Enumerate all permitted output sets independently of the ordering algorithm.
    vocab="abcde"; base=tuple("ebd")
    possible=[r for k in range(4) for r in permutations(vocab,k)]
    n=Counter();ties=Counter()
    for a,b in product(possible,repeat=2):
        worlds=[base,a,b]
        top,vals=vote(worlds,ties)
        winners=max(sum(len(set(s)&set(row)) for row in worlds) for s in combinations(vocab,3))
        assert vals["stable_mass"]==winners and len(top)==3
        n["three_world_instances"]+=1
    assert all(ties.get(t,0)>0 for t in ("membership","reciprocal_rank","original_rank","lexical"))
    assert vote([[]])==([],{"n_worlds":1,"stable_mass":0,"base_mass":0})
    return dict(n,empty_baseline_case=1,adjacent_pairs_by_first_decisive_key=dict(ties))


if __name__=="__main__":
    file=HERE/"predictions.json.gz"
    original=read(file)
    out=dict(frozen_predictions_sha256=sha256(file.read_bytes()).hexdigest(),official=official(original["official"]),
             late=late(original["late"]),finite_check=synthetic())
    data=(json.dumps(out,sort_keys=True,indent=2)+"\n").encode()
    if "--verify" in sys.argv:assert (HERE/"audit.json").read_bytes()==data
    else:(HERE/"audit.json").write_bytes(data)
    print(out["official"],out["late"]["raw_replay"],out["finite_check"])
