"""Permute the authors' original file slots using history; the label store is never opened."""
import argparse
from collections import Counter
from fractions import Fraction
from prepare import HERE, PROTO, RETRIEVERS, digest, read, write

ARMS=("base","count","size","shift")


def order(source, anchor, events, arm):
    positions={p:i for i,p in enumerate(source,1)}
    if arm=="base":
        return list(range(1,21))
    eligible=[(m,ids) for _,m,ids in events if m>=2]
    values=[Fraction(1,m-1) for m,_ in eligible]
    if arm=="count":
        values=[1]*len(eligible)
    elif arm=="shift" and values:
        values=values[-1:]+values[:-1]
    strength=Counter()
    for (_,files),weight in zip(eligible,values,strict=True):
        for p in files:
            if p in positions:
                strength[p]+=weight
    rest=[p for p in source if p!=anchor]
    def score(p):
        total=Fraction(1,8+positions[p])
        if strength[p]>0:
            higher=sum(v>strength[p] for v in strength.values())
            total+=Fraction(1,9+higher)
        return total
    proposed=sorted(rest,key=lambda p:(-score(p),positions[p]))
    if anchor in positions:
        proposed.insert(positions[anchor]-1,anchor)
    assert sorted(proposed)==sorted(source)
    return [positions[p] for p in proposed]


def run():
    data=read(HERE/"inputs.json.gz")
    assert data["protocol"]==PROTO==digest(HERE/"PROTOCOL_RU.md")
    result={}
    for q,r in data["tasks"].items():
        result[q]={}
        for method in RETRIEVERS:
            if "disabled" in r:
                result[q][method]={k:list(range(1,21)) for k in ARMS}
                continue
            result[q][method]={arm:order(r["published"][method],r["anchor"],r["events"],arm) for arm in ARMS}
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    ranks=run()
    file=HERE/"ranked-indices.json.gz"
    if args.verify:
        assert read(file)==ranks
    else:
        write(file,ranks)
    names=("PROTOCOL_RU.md","prepare.py","inputs.json.gz","rank.py",file.name)
    seal={n:digest(HERE/n) for n in names}
    if args.verify:
        assert seal==read(HERE/"seal.json")
    else:
        write(HERE/"seal.json",seal)
    print("Explicit permutations sealed on",len(ranks),"queries x 3 sources x 4 policies.")
