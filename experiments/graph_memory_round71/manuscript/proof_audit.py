"""Independent check of equal-width X3C source construction and winner equivalence."""
from collections import Counter
import argparse
import itertools
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"groups"))
import cover


def audit(n,family,max_active):
    rows,blocks,fixed=cover.encode(n,family)
    d=2*n-2
    assert len(rows)==2*len(family)+2 and all(len(files)==len(set(files))==den==d for den,files in rows)
    padding=[p for _,files in rows for p in files if p>2*n]
    assert len(padding)==len(set(padding))
    assert fixed==3<<(len(rows)-2) and all(bits==3<<(2*i) for i,bits in enumerate(blocks))
    out=Counter()
    for k in range(min(max_active,len(family))+1):
        for chosen in itertools.combinations(range(len(family)),k):
            kept=[2*i+j for i in chosen for j in (0,1)]+[len(rows)-2,len(rows)-1]
            score=Counter(); last={}
            for ix in kept:
                for pos,p in enumerate(rows[ix][1]):
                    score[p]+=1
                    last[p]=(ix,-pos)
            freq=Counter(e for i in chosen for e in family[i])
            assert score[0]==k+1
            assert all(score[e+1]==k+2-freq[e] and score[n+e+1]==k+freq[e] for e in range(n))
            oracle=max(score,key=lambda p:(score[p],last[p]))
            is_cover=all(freq[e]==1 for e in range(n))
            assert (oracle==0)==is_cover
            out["subsets"]+=1
            out["covers"]+=is_cover
            out["no_cover"]+=not is_cover
    return dict(out)


def main():
    summary={}
    for n,triples,lim in ((3,[(0,1,2)],1),(6,list(itertools.combinations(range(6),3)),4),
                           (9,[(0,1,2),(3,4,5),(6,7,8),(2,5,8),(1,4,7),(0,3,6)],6),
                           (9,[],0)):
        key=f"{n}/{len(triples)}/{lim}"
        summary[key]=audit(n,triples,lim)
    return summary


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=main()
    p=HERE/"proof-audit.json"
    if args.verify: assert json.loads(p.read_bytes())==result
    else: p.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf8")
    print(result)
