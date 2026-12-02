"""Exact integer implementation of the released R63 weighted ranking and bounded event projection."""
from collections import Counter
from itertools import combinations
from math import lcm
from pathlib import Path
import sys

EXP=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(EXP/"graph_memory_round63/path_control"))
from rank import similarity

SCALE=lcm(*range(9,29))
WEIGHT=[SCALE//(9+i) for i in range(20)]
MODES=("native","path","history","path_history")

def atoms(row):
    grouped={}
    for slots in row["events"]:
        for sha,_,indices in slots:
            grouped.setdefault(sha,Counter()).update(indices)
    ids=sorted(sha for sha,v in grouped.items() if v)
    return ids,[tuple(sorted(grouped[sha].items())) for sha in ids],len(grouped)-len(ids)

class Ranker:
    def __init__(self,row):
        self.ids,self.vectors,self.empty=atoms(row)
        self.n=len(self.ids)
        self.full=(1<<self.n)-1
        self.native=tuple(range(len(row["paths"])))
        assert len(self.native)==20
        self.mobile=tuple(i for i,p in enumerate(row["paths"]) if p not in row["anchors"])
        self.free=frozenset(self.mobile)
        values={i:max((similarity(row["paths"][i],a) for a in row["anchors"]),default=(0,)*5) for i in self.mobile}
        self.base_path={i:WEIGHT[i]+(WEIGHT[sum(a>v for a in values.values())] if any(v) else 0) for i,v in values.items()}
        self.path=self.fill(sorted(self.mobile,key=lambda i:-self.base_path[i]))
        self.count_cache={0:(0,)*20}
        self.score_cache={}
        self.rank_cache={}
        self.calls=0

    def fill(self,ordered):
        it=iter(ordered)
        return tuple(next(it) if i in self.free else i for i in self.native)

    def counts(self,mask):
        if mask not in self.count_cache:
            bit=mask & -mask
            totals=list(self.counts(mask^bit))
            for i,n in self.vectors[bit.bit_length()-1]:
                totals[i]+=n
            self.count_cache[mask]=tuple(totals)
        return self.count_cache[mask]

    def orders(self,mask):
        if mask not in self.rank_cache:
            counts=self.counts(mask)
            if counts not in self.score_cache:
                hist=Counter(counts[i] for i in self.mobile)
                rank=0
                weight={0:0}
                for v in sorted((v for v in hist if v),reverse=True):
                    weight[v]=WEIGHT[rank]
                    rank+=hist[v]
                self.score_cache[counts]=tuple(self.fill(sorted(self.mobile,key=lambda i:-(base[i]+weight[counts[i]])))
                                              for base in (WEIGHT,self.base_path))
            self.rank_cache[mask]=self.score_cache[counts]
        return self.rank_cache[mask]

    def all_orders(self,mask):
        return dict(zip(MODES,(self.native,self.path,*self.orders(mask))))

    def views(self,mask,k):
        a,b=self.orders(mask)
        return a[:k],b[:k]

    def minimize(self,k,selected_only=False):
        target=self.views(self.full,k)
        original=[self.views(self.full^(1<<i),k) for i in range(self.n)]
        forced=[] if selected_only else [i for i in range(self.n) if original[i]!=target]
        forced_mask=sum(1<<i for i in forced)
        opt=[i for i in range(self.n) if not forced_mask&(1<<i)]
        calls=0
        def valid(mask):
            nonlocal calls
            calls+=1
            if selected_only:
                return self.orders(mask)[1][:k]==target[1]
            if self.views(mask,k)!=target:
                return False
            # Every omitted atom is nonmandatory, so withdrawing it in the reference gives target.
            for i in range(self.n):
                if mask&(1<<i) and self.views(mask^(1<<i),k)!=original[i]:
                    return False
            return True
        if len(opt)<=12:
            for n in range(len(opt)+1):
                for choice in combinations(opt,n):
                    mask=forced_mask | sum(1<<i for i in choice)
                    if valid(mask):
                        return mask,dict(exact=True,required=len(forced),tested=calls,optional=len(opt))
        mask=self.full
        while True:
            prev=mask
            for i in reversed(opt):
                bit=1<<i
                if mask&bit and valid(mask^bit):
                    mask^=bit
            if prev==mask:
                break
        return mask,dict(exact=mask==forced_mask,required=len(forced),tested=calls,optional=len(opt))

    def verify_contract(self,mask,k):
        checks=Counter();errors=Counter();set_errors=Counter()
        for i in range(-1,self.n):
            tag="base" if i==-1 else "withdraw"
            flag=0 if i==-1 else 1<<i
            multiplicity=1+self.empty if i==-1 else 1
            aa=self.all_orders(mask&~flag)
            bb=self.all_orders(self.full&~flag)
            for mode in MODES:
                field=tag+"/"+mode
                q=aa[mode][:k];ref=bb[mode][:k]
                # Empty original events have the same behavior as no withdrawal, but are still explicit tests.
                for field,n in ([(field,1),("withdraw/"+mode,self.empty)] if i==-1 else [(field,multiplicity)]):
                    if n:
                        checks[field]+=n
                        if q!=ref:
                            errors[field]+=n
                        if set(q)!=set(ref):
                            set_errors[field]+=n
        return dict(checks=dict(checks),order_errors=dict(errors),set_errors=dict(set_errors))
