"""Coupled rank-infeasibility certificates inside the unchanged R76 Dijkstra queue."""
from math import inf
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0,str(EXP / "graph_memory_round76/astar"))
import engine

Original = engine.Frontier


class Projected(Original):
    """Exact rejection predicates on the subset of active target-supporting groups."""
    stats = None

    def __init__(self,state,costs):
        super().__init__(state,costs)
        idx = state.index
        p = state.p
        self.fixed_score = idx.score[0][p]
        self.fixed_tag = idx.tag[0][p]
        self.variable = state.movable[p]
        self.target_groups = [(1<<(j-1),idx.score[j][p],idx.tag[j][p],j)
                              for j in idx.all_groups[1:] if idx.score[j][p]]
        self.cache = {}
        # A certificate cannot use a rival that fails to outscore the target when only
        # the pinned evidence remains. This condition is necessary, never sufficient.
        self.candidates = [r for r in state.rivals if (idx.score[0][r],idx.tag[0][r]) >
                           (self.fixed_score,self.fixed_tag)]
        fixed_keys = sorted(((idx.score[0][r],idx.tag[0][r]) for r in self.candidates),reverse=True)
        self.runner = fixed_keys[1] if len(fixed_keys)>=2 else None

    def box(self,live):
        if self.runner is None:
            return False
        upper = self.fixed_score
        tag = self.fixed_tag
        for bit,score,next_tag,_ in self.target_groups:
            if bit & live:
                upper += score
                if next_tag>tag:
                    tag = next_tag
        return self.runner > (upper,tag)

    def rejected(self,live):
        return self.box(live)

    def assess(self,mask,mode):
        live = self.variable & ~mask
        stats = self.stats
        if stats is not None:
            stats["certificate_checks"] += 1
        if live in self.cache:
            impossible = self.cache[live]
            if stats is not None:
                stats["projection_hits"] += 1
        else:
            impossible = self.rejected(live)
            self.cache[live] = impossible
            if stats is not None:
                stats["distinct_projections"] += 1
        if impossible:
            if stats is not None:
                stats["certified_visited"] += 1
                stats["certified_beyond_box"] += int(not self.box(live))
            return None,inf
        return super().assess(mask,mode)


class Coupled(Projected):
    def __init__(self,state,costs):
        super().__init__(state,costs)
        idx = state.index
        self.deficits = []
        if len(self.candidates)>=2:
            for r in self.candidates:
                penalties = [(bit,personal-idx.score[j][r]) for bit,personal,_,j in self.target_groups
                             if personal>idx.score[j][r]]
                self.deficits.append((idx.score[0][r]-self.fixed_score,idx.tag[0][r],penalties))

    def rejected(self,live):
        if not self.deficits:
            return False
        tag = self.fixed_tag
        for bit,_,next_tag,_ in self.target_groups:
            if bit&live and next_tag>tag:
                tag = next_tag
        strong = 0
        for margin,minimum_tag,penalties in self.deficits:
            for bit,loss in penalties:
                if bit&live:
                    margin -= loss
                    if margin<0:
                        break
            if margin>0 or (margin==0 and minimum_tag>tag):
                strong += 1
                if strong==2:
                    return True
        return False


ARMS = {"L":Original,"I":Projected,"C":Coupled}


def choose(arm,stats=None):
    """Bind the plan before the timer. The frozen solver constructs it after shortcuts."""
    cls = ARMS[arm]
    if arm!="L":
        cls.stats = stats
    engine.Frontier = cls
