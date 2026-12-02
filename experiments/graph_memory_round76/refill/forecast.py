"""Choose a previously suggested address, then append only the observed hand-off to memory."""
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from pathlib import Path, PurePosixPath
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"binding"))
from cards import archive
sys.path.insert(0,str(HERE.parent/"transfer"))
from run_transfer import get_rows, key_parts


class Suggestions:
    def __init__(self):
        self.count=Counter()
        self.neighbors=defaultdict(Counter)

    def write(self,observed):
        self.count.update(set(observed))
        for a,b in combinations(sorted(set(observed)),2):
            self.neighbors[a][b]+=1
            self.neighbors[b][a]+=1

    def choose(self,files):
        added=dict(graph=None,pop=None,directory=None,always=None)
        if not 1<=len(files)<=2:return added,None
        pool=sorted(self.count.keys()-set(files))
        if not pool:return added,None
        top_freq=max(pool,key=self.count.__getitem__)
        added["always"]=top_freq
        best={}
        for anchor in files:
            for candidate,n in self.neighbors.get(anchor,{}).items():
                if candidate in files or n<2 or 2*n<self.count[anchor]:continue
                key=(Fraction(n,self.count[anchor]),n,self.count[candidate])
                if candidate not in best or key>best[candidate][0]:best[candidate]=(key,anchor)
        if not best:return added,None
        selected=max(sorted(best),key=lambda p:best[p][0])
        (_,n,_),anchor=best[selected]
        dirs={PurePosixPath(p).parent for p in files}
        added.update(graph=selected,pop=top_freq,directory=max(pool,key=lambda p:(PurePosixPath(p).parent in dirs,self.count[p])))
        return added,dict(anchor=anchor,support=n,anchor_count=self.count[anchor])


def run():
    memory=defaultdict(Suggestions)
    rows=[]
    for r in get_rows(HERE.parent/"transfer/inputs.jsonl.gz"):
        repo,_=key_parts(r["id"])
        state=memory[(r["panel"],repo)]
        added,edge=state.choose(r["files"])
        rows.append(dict(id=r["id"],repo=repo,panel=r["panel"],base=r["files"][:3],extra=added,source=edge))
        state.write(r["files"])
    return rows


if __name__=="__main__":
    rows=run()
    archive(HERE/"predictions.json.gz",rows,"--verify" in sys.argv)
    print("sealed",len(rows),"graph additions",sum(r["source"] is not None for r in rows))
