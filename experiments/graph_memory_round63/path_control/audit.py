"""Independent event-level placebo and full-rank checks on the target-free ARB projection."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from math import lcm
import re
from rank import HERE, INPUT, read, write

WEIGHT = lcm(*range(9,29))


def profile(path):
    def split(c):
        separated = "".join((" " if i and c[i-1] in "abcdefghijklmnopqrstuvwxyz0123456789"
                             and char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" else "")+char for i,char in enumerate(c))
        return tuple(w for w in re.findall("[a-z0-9]+",separated.lower()) if w not in {
            "test","tests","spec","specs","src","lib","main","init","__init__"})
    pieces=path.split("/")
    return split(pieces[-1].rsplit(".",1)[0]), tuple(k for s in pieces[:-1] if (k:=split(s)))


def sim(x,y):
    a,d=x
    b,e=y
    def overlap(a,b):
        aa,bb=set(a),set(b)
        return Fraction(2*len(aa.intersection(bb)),len(aa)+len(bb)) if aa or bb else 0
    def count(left,right):
        return next((i for i,(l,r) in enumerate(zip(left,right)) if l!=r),min(len(left),len(right)))
    return (int(bool(a) and a==b),overlap(a,b),count(d[::-1],e[::-1]),
            overlap([w for s in d for w in s],[w for s in e for w in s]),count(d,e))


def check():
    inputs=read(INPUT)
    ranks=read(HERE/"ranks.json.gz")
    n_events=n_arms=n_empty=0
    for q,r in inputs.items():
        anchors=[profile(s) for s in r["anchors"]]
        fixed={i for i,p in enumerate(r["paths"]) if p in r["anchors"]}
        mobile=sorted(set(range(20))-fixed)
        scores={i:max((sim(profile(r["paths"][i]),a) for a in anchors),default=(0,)*5) for i in mobile}
        equivalent=defaultdict(list)
        for i,s in scores.items():
            equivalent[s].append(i)
        replacement={}
        for block in equivalent.values():
            block.sort(key=lambda i:(sha256(q.encode()+b"\x00"+r["paths"][i].encode()).digest(),i))
            for source,recipient in zip(block,block[-1:]+block[:-1]):
                replacement[source]=recipient
        observed=Counter()
        placebo=Counter()
        for history in r["events"]:
            for rev,total,idx in history:
                altered=[replacement[j] for j in idx]
                assert len(altered)==len(set(altered))==len(idx)
                assert Counter(scores[j] for j in altered)==Counter(scores[j] for j in idx)
                assert total>=len(altered) and len(rev)==40
                observed.update(idx)
                placebo.update(altered)
                n_events+=1
                n_empty+=not idx
        def term(values,positive):
            return {i:(WEIGHT//(9+sum(values[j]>values[i] for j in mobile)) if positive(values[i]) else 0)
                    for i in mobile}
        path=term(scores,any)
        hist=term(observed,bool)
        null=term(placebo,bool)
        for name,add in (("native",()),("history",(hist,)),("path",(path,)),
                         ("path_history",(path,hist)),("path_reassigned",(path,null))):
            want=sorted(mobile,key=lambda i:(-(WEIGHT//(9+i)+sum(v[i] for v in add)),i))
            projected=ranks[q][name]
            assert all(projected[i]==i for i in fixed)
            assert [j for j in projected if j not in fixed]==want
            n_arms+=1
    return dict(n_queries=len(inputs),n_ranks=n_arms,anchor_episode_rows=n_events,
                episode_rows_without_in_pool_candidates=n_empty,all_five_exact=True,
                within_path_block_event_multiplicities_preserved=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    obj=check()
    if args.verify:
        assert read(HERE/"audit.json")==obj
    else:
        write(HERE/"audit.json",obj)
    print(obj)
