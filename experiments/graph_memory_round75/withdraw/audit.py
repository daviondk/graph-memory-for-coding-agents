"""Independently replay submitted frequency, two-card similarity, and blended top threes."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product
import json
from math import lcm
from pathlib import Path
import random
import sys

HERE=Path(__file__).resolve().parent

def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))

def normalized(events):
    common=lcm(*(den for _,(_,den),_ in events))
    postings={}
    for number,(num,den),edited in events:
        assert len(edited)==len(set(edited))
        for p in edited:
            postings.setdefault(p,[]).append((number,num*(common//den)))
    return {p:sorted(occurrences,reverse=True) for p,occurrences in postings.items()}

def build(postings,withdrawn,keep=None):
    freq={}
    similarity={}
    for p,occurrences in postings.items():
        live=[(t,x) for t,x in occurrences if t not in withdrawn]
        if not live:
            continue
        # The path ordinal was assigned by lexical order of the original path.
        freq[p]=(len(live),max(t for t,x in live),-p)
        cache=occurrences if keep is None else occurrences[:keep]
        eligible=[x for t,x in cache if t not in withdrawn]
        available=max(eligible[:2],default=-1)
        similarity[p]=(available,)+freq[p]
    f=sorted(freq,key=freq.get,reverse=True)[:3]
    s=sorted(similarity,key=similarity.get,reverse=True)[:3]
    mixed=f[:1]
    for order in (s,f):
        for p in order:
            if p not in mixed:
                mixed.append(p)
                break
    return [f,s,mixed]

def synthetic():
    # A formerly inactive third card can change the leading text file after deletion.
    history=[[1,[1,1],[0]],[2,[1,10],[0]],[3,[2,10],[0]],[4,[3,5],[1]]]
    posts=normalized(history)
    before=build(posts,set());exact=build(posts,{3})
    short=build(posts,{3},2)
    assert before[1][0]==1 and exact[1][0]==0 and short[1][0]==1
    # Identical rational similarities from different fractions still order by count, last index, then path.
    tied=normalized([[1,[1,2],[0,2]],[2,[2,4],[0,1]],[3,[3,6],[1,2]]])
    assert build(tied,set())[1]==[1,2,0]
    assert build(tied,{3})[1]==[0,1,2]
    # An entire winning triple may vanish, admitting former positions 4, 5 and 6.
    outside=normalized([[1,[1,2],[3,4,5]],[2,[2,4],[2,1,0]]])
    old=build(outside,set());new=build(outside,{2})
    assert old[0]==old[1]==[0,1,2] and new[0]==new[1]==[3,4,5]
    # Two independent deletions applied together can expose a fourth historical card.
    past=normalized([[1,[1,1],[0]],[2,[1,10],[0]],[3,[2,10],[0]],[4,[3,10],[0]],[5,[4,5],[1]]])
    assert build(past,{3,4})[1]==[0,1] and build(past,{3,4},3)[1]==[1,0]
    assert build(normalized([]),set())==[[],[],[]]
    worlds=0;fixtures=0
    patterns=[(mask,s) for mask in range(1,8) for s in (0,1)]
    for length in (1,2,3):
        for choices in product(patterns,repeat=length):
            events=[[i,[s,1],[p for p in range(3) if mask&(1<<p)]] for i,(mask,s) in enumerate(choices)]
            postings=normalized(events)
            fixtures+=1
            for number,_,_ in events:
                assert build(postings,{number})==build(postings,{number},3)
                worlds+=1
    rng=random.Random(75066)
    random_worlds=0
    for _ in range(200):
        n=rng.randrange(1,9)
        events=[[i,[rng.randrange(6),rng.randrange(1,9)],rng.sample(range(n),rng.randrange(1,n+1))] for i in range(rng.randrange(1,12))]
        postings=normalized(events)
        for t,_,_ in events:
            assert build(postings,{t})==build(postings,{t},3)
            random_worlds+=1
    return dict(exhaustive_histories=fixtures,exhaustive_withdrawals=worlds,random_histories=200,random_withdrawals=random_worlds,
                hidden_third={"base":before,"exact":exact,"two_cards":short},incoming_three={"base":old,"after":new},
                two_deletions={"exact":build(past,{3,4}),"three_cached":build(past,{3,4},3)})

def inspect():
    seeds=HERE/"snapshots.json.gz";outputs=HERE/"predictions.json.gz"
    official=HERE.parents[1]/"graph_memory_round74/official/predictions.json.gz"
    prior={r["id"]:r for r in read(official)["rows"]}
    frozen={row["id"]:row for row in read(outputs)["rows"]}
    counters=Counter()
    for snap in read(seeds):
        iid=snap["id"]; row=frozen[iid]
        numbers=[n for n,_,_ in snap["events"]]
        assert numbers==sorted(set(numbers)) and len(numbers)==len(row["worlds"])
        names=snap["paths"]
        postings=normalized(snap["events"])
        assert set(postings)==set(range(len(names)))
        base=build(postings,set())
        assert base==row["base"]
        assert [[names[j] for j in v] for v in base]==[prior[iid]["arms"][k] for k in ("frequency","fifo2","mix_fifo")]
        counters["base"]+=1
        for saved,number in zip(row["worlds"],numbers):
            n,truth,approx=saved
            assert n==number
            exact=build(postings,{n})
            assert exact==truth==build(postings,{n},3)
            truncated=build(postings,{n},2)
            assert truncated[0]==truth[0] and truncated[1:]==approx
            counters["worlds"]+=1
            for mode,j in (("freq",0),("text",1),("mix",2)):
                counters["change_"+mode]+=base[j]!=truth[j]
                counters["two_error_"+mode]+=truth[j]!=truncated[j]
    assert counters["base"]==109 and counters["worlds"]==3582
    return dict(counts=dict(counters),synthetic=synthetic(),source_sha256={f.name+("-r74" if f==official else ""):sha256(f.read_bytes()).hexdigest() for f in (seeds,outputs,official)})

if __name__=="__main__":
    result=inspect(); out=HERE/"audit.json"
    if "--verify" in sys.argv:
        assert json.loads(out.read_text())==result
    else:
        out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(result["counts"],result["synthetic"]["exhaustive_withdrawals"],result["synthetic"]["random_withdrawals"])
