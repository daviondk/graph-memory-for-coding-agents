"""Bit-parallel runner-up maps from absolute keys or relative group votes."""
from collections import Counter
from functools import lru_cache
from math import lcm
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from certificates import Index, bitmap, greater, slices


def common_all(case,requested):
    events,fixed,groups,_=case
    result=bitmap(events,fixed,groups)
    return {p:result[p] for p in requested}


def common_one(case,requested):
    events,fixed,groups,_=case
    index=Index(events,fixed,groups)
    rows=list(slices(index,len(groups)))
    out={}
    for path in requested:
        p=index.ids[path]
        key,present=rows[p]
        one=two=0
        for r,(other,_) in enumerate(rows):
            if r==p:
                continue
            above=greater(other,key)
            two |= one & above
            one |= above
        out[path]=present & one & ~two
    return out


class Relative:
    def __init__(self,case,stats=None):
        events,fixed,groups,_=case
        total=1<<len(groups)
        self.full=(1<<total)-1
        self.sel=[((self.full//((1<<(1<<i))+1))<<(1<<i)) for i in range(len(groups))]
        owner=[-1]*len(events)
        for j,g in enumerate(groups):
            while g:
                bit=g&-g
                owner[bit.bit_length()-1]=j
                g ^=bit
        denominator=lcm(*(d for d,_ in events))
        stride=max(len(paths) for _,paths in events)+1
        self.support={}
        self.present={}
        for seq,(den,paths) in enumerate(events):
            j=owner[seq]
            weight=denominator//den
            selector=self.full if j==-1 else self.sel[j]
            for i,path in enumerate(paths):
                local=self.support.setdefault(path,{})
                score,_=local.get(j,(0,0))
                local[j]=(score+weight,(seq+1)*stride-i)
                self.present[path]=self.present.get(path,0)|selector
        self.stats=stats

    def threshold(self,terms,cut):
        full=self.full
        terms.sort(reverse=True)
        suffix=[0]*(len(terms)+1)
        for j in range(len(terms)-1,-1,-1):
            suffix[j]=suffix[j+1]+terms[j][0]

        @lru_cache(maxsize=None)
        def ge(j,need):
            if need<=0:return full
            if suffix[j]<need:return 0
            wt,selector=terms[j]
            yes=ge(j+1,need-wt)
            no=ge(j+1,need)
            return no | (selector & (yes^no))

        try:
            gt=ge(0,cut+1)
            eq=ge(0,cut) & ~gt
            if self.stats is not None:
                self.stats["threshold_states"]+=ge.cache_info().currsize
            return gt,eq
        finally:
            # Release cached big integers even when cyclic GC is off in the timer.
            ge.cache_clear()
            del ge

    def above(self,r,p):
        s,t=self.support[r],self.support[p]
        full=self.full
        rs,rt=s.get(-1,(0,0)); ps,pt=t.get(-1,(0,0))
        low=high=rs-ps
        terms=[]
        times=[]
        pinned_latest=max(rt,pt)
        for j in s.keys() | t.keys():
            if j<0:continue
            u,ut=s.get(j,(0,0)); v,vt=t.get(j,(0,0))
            diff=u-v
            if diff>0:
                high+=diff
                terms.append((diff,self.sel[j]))
            elif diff<0:
                low+=diff
                terms.append((-diff,full^self.sel[j]))
            newest=max(ut,vt)
            if newest>pinned_latest:
                times.append((newest,j,ut>vt))
        if self.stats is not None:
            self.stats["relative_pairs"]+=1
        if low>0 or high<0:
            if self.stats is not None:
                self.stats["strict_interval"]+=1
            return full if low>0 else 0
        gt,eq=self.threshold(terms,-low)
        if not eq:return gt
        recent=full if rt>pt else 0
        for _,j,r_wins in sorted(times):
            if r_wins:recent|=self.sel[j]
            else:recent&=~self.sel[j]
        return gt | (eq & recent)

    def maps(self,requested):
        # If both endpoints were requested, use one orientation and invert on their union.
        states={p:[0,0] for p in requested}
        earlier=set()
        def add(p,above):
            row=states[p]
            row[1]|=row[0]&above
            row[0]|=above
        for p in requested:
            for r in self.support:
                if r==p or r in earlier:
                    continue
                above=self.above(r,p)
                add(p,above)
                if r in states:
                    add(r,(self.present[r]|self.present[p])&~above)
            earlier.add(p)
        return {p:self.present[p] & one & ~two for p,(one,two) in states.items()}


def relative(case,requested):
    return Relative(case).maps(requested)


PLANS={"All":common_all,"One":common_one,"Relative":relative}
