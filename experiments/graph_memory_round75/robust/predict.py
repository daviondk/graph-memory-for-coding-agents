"""Freeze paired recommendations without loading any target-grade file."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"withdraw"))
from operators import SnapshotIndex, blend
from project import BASE, R74, SOTA, extract, feedback, first_user, get_roster, read, save


def consensus(names, baseline, worlds):
    frequency, reciprocal = Counter(), Counter()
    n = 0
    for top in worlds:
        n += 1
        for rank, p in enumerate(top,1):
            frequency[p] += 1
            reciprocal[p] += 6 // rank
    base_rank = {p:i for i,p in enumerate(baseline)}
    result = sorted(frequency, key=lambda p:(-frequency[p],-reciprocal[p],base_rank.get(p,3),p))[:3]
    assert len(result)==len(baseline)
    old_mass = sum(frequency[p] for p in baseline)
    new_mass = sum(frequency[p] for p in result)
    assert new_mass>=old_mass
    return {"base":[names[p] for p in baseline], "stable":[names[p] for p in result],
            "n_worlds":n,"base_mass":old_mass,"stable_mass":new_mass}


def official():
    archive = read(R74/"official/predictions.json.gz")["rows"]
    scenes = {r["id"]:r["paths"] for r in read(HERE.parent/"withdraw/snapshots.json.gz")}
    saved = {r["id"]:r for r in read(HERE.parent/"withdraw/predictions.json.gz")["rows"]}
    output = []
    for old in archive:
        iid = old["id"]
        scene = saved.get(iid)
        names = scenes.get(iid,[])
        base = scene["base"][2] if scene else []
        alternatives = (w[1][2] for w in scene["worlds"]) if scene else ()
        row = consensus(names, base, [base,*alternatives])
        assert row["base"] == old["arms"]["mix_fifo"]
        output.append(dict(row,id=iid,repo=old["repo"]))
    return output


def late(base):
    src = R74/"holdout"
    prior = {r[1]:r for r in read(src/"predictions.json.gz")["rows"]}
    submitted = {iid for _,iid,_,status in read(src/"ledger.json.gz")["rows"] if status=="submitted"}
    sys.path[:0] = [str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(base/"scripts")]
    from policy import valid
    out=[]
    for repo, group in sorted(get_roster(base)[0].items()):
        past = []
        for pr,iid,rel,_,phase in group:
            predicted = iid in prior
            if predicted:
                source = base/"benchmark"/rel
                text, status = first_user(source)
                assert status=="ok"
                words,status = extract(text)
                assert status=="ok"
                q=set(words)
                names=sorted({p for _,_,paths in past for p in paths})
                mapping={p:i for i,p in enumerate(names)}
                events=[]
                for number,terms,edits in past:
                    assert number < pr
                    ratio=Fraction(len(q&terms),len(q|terms))
                    events.append((number,(ratio.numerator,ratio.denominator),[mapping[p] for p in edits]))
                index=SnapshotIndex({"paths":names,"events":events})
                top=blend(index.freq[:3],index.text[:3])
                worlds=(index.affected(number)[2] for number,_,_ in events)
                pseudonyms=[sha256(p.encode()).hexdigest()[:16] for p in names]
                row=consensus(pseudonyms,top,[top,*worlds])
                assert row["base"]==prior[iid][4][3], iid
                out.append(dict(row,id=iid,repo=repo))
            # The target's own submitted paths can only influence subsequent predictions.
            if iid in submitted:
                source=base/"benchmark"/rel
                text,status=first_user(source)
                words,status=extract(text)
                assert status=="ok"
                paths,status=feedback(source,valid)
                assert status=="submitted" and paths
                past.append((pr,set(words),paths))
    assert {r["id"] for r in out} == set(prior)
    return out


if __name__=="__main__":
    data={"official":official(),"late":late(BASE)}
    save(HERE/"predictions.json.gz",data,"--verify" in sys.argv)
    print({name:(len(rows),sum(r["n_worlds"] for r in rows)) for name,rows in data.items()})
