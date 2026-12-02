"""Exact single-file protection certificates, built from bit slices or conditional rank queries."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round78/conflicts"))
from dual import bits, build_index, diagnose, order
sys.path.insert(0,str(EXP/"graph_memory_round73/bitmap"))
from operators import Index, bitmap, greater, slices
sys.path.insert(0,str(EXP/"graph_memory_round77/point/sparse"))
from sparse_world import SparseWorld, engine

engine.World = SparseWorld


def one_bitmap(events,fixed,groups,target):
    index = Index(events,fixed,groups)
    keys = list(slices(index,len(groups)))
    position = index.ids[target]
    target_key, present = keys[position]
    any_ahead = two_ahead = 0
    for i,(rival_key,_) in enumerate(keys):
        if i == position:
            continue
        ahead = greater(rival_key,target_key)
        two_ahead |= any_ahead & ahead
        any_ahead |= ahead
    return present & any_ahead & ~two_ahead


class Materialized:
    def __init__(self, case, cap, which):
        self.case = case
        events,fixed,groups,target = case
        if which=="All":
            worlds=bitmap(events,fixed,groups)[target]
        else:
            worlds=one_bitmap(events,fixed,groups,target)
        self.worlds_represented=1<<len(groups)
        candidates=[]
        weights=engine.prices(events,groups)
        for bit in bits(worlds):
            withdraw=(self.worlds_represented-1) ^ (bit.bit_length()-1)
            price=sum(w for j,w in enumerate(weights) if withdraw>>j&1)
            candidates.append((price,withdraw.bit_count(),withdraw))
        candidates.sort()
        self.base=candidates[0][2]
        self.allowed=[m for price,_,m in candidates if cap=="unlimited" or price==candidates[0][0]]
        self.traces,self.cores=build_index(self.base,self.allowed)

    def boundary(self):
        return self.traces,self.cores

    def visit(self,pins):
        violations,release=diagnose(pins,self.traces,self.cores)
        mask=pins^release
        witness=next(w for w in self.allowed if w&mask==0)
        return min(violations,default=None),release,witness


class Conditional:
    def __init__(self,case,cap,instrument=False):
        self.case=case
        self.cache={}
        self.counters=Counter()
        self.internal=Counter() if instrument else None
        self.limit=None
        price,self.base=self.lookup(0)
        self.limit=price if cap=="minimum" else None

    def lookup(self,keep):
        if keep not in self.cache:
            events,fixed,groups,target=self.case
            indices=[i for i in range(len(groups)) if not keep>>i&1]
            mandatory=fixed | sum(group for i,group in enumerate(groups) if keep>>i&1)
            result=engine.solve(events,mandatory,[groups[i] for i in indices],target,"dijkstra_late",self.internal)
            if result is None:
                self.cache[keep]=None
            else:
                price,_,mask=result
                removed=sum(1<<j for i,j in enumerate(indices) if mask>>i&1)
                self.cache[keep]=(price,removed)
        result=self.cache[keep]
        if result is not None and (self.limit is None or result[0]<=self.limit):
            return result
        return None

    def boundary(self):
        witnesses={self.base}
        # A candidate blocking all current traces is either a certified prohibition
        # or yields a new witness disjoint from that candidate.
        while True:
            traces,cores=build_index(self.base,witnesses)
            for core in cores:
                result=self.lookup(core)
                if result is not None:
                    witness=result[1]
                    assert witness not in witnesses
                    witnesses.add(witness)
                    break
            else:
                return traces,cores

    def least_core(self,pins):
        # Descending-bit deletion retains the numerically smallest infeasible subset.
        core=pins
        for bit in reversed(list(bits(pins))):
            if self.lookup(core^bit) is None:
                core ^= bit
        return core

    def visit(self,pins):
        result=self.lookup(pins)
        if result is not None:
            return None,0,result[1]
        first=self.least_core(pins)
        conflicts=[first]
        while True:
            # build_index computes inclusion-minimal hitting sets of these conflicts.
            _,releases=build_index(pins,conflicts)
            release=min(releases,key=order)
            remaining=pins^release
            result=self.lookup(remaining)
            if result is not None:
                return first,release,result[1]
            core=self.least_core(remaining)
            assert core not in conflicts
            conflicts.append(core)
