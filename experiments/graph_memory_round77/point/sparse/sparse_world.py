"""Cold weighted-query state with one support bit per observed position."""
from math import lcm
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]/"graph_memory_round76/astar"))
import engine

DenseWorld = engine.World


class SparseWorld:
    second = DenseWorld.second

    def __init__(self, events, fixed, groups, target):
        n = len(events)
        assert fixed and sum(g.bit_count() for g in groups)+fixed.bit_count()==n
        assert fixed+sum(groups)==(1<<n)-1
        self.g = len(groups)
        self.all = (1<<self.g)-1
        self.dropped = 0
        owner = [-1]*n
        contributions = []
        for j,g in enumerate(groups):
            while g:
                bit = g & -g
                owner[bit.bit_length()-1] = j
                g ^= bit
            contributions.append({})

        scale = lcm(*(den for den,_ in events))
        tag_stride = 1+max(len(row) for _,row in events)
        self.stride = n*tag_stride+1
        ids = {}
        scores, marks, movable = [], [], []
        fixed_scores, fixed_tags = [], []
        for seq,(den,paths) in enumerate(events):
            j=owner[seq]
            weight=scale//den
            newest=(seq+1)*tag_stride
            group_bit=(1<<j) if j>=0 else 0
            updates=contributions[j] if j>=0 else None
            for pos,f in enumerate(paths):
                k=ids.get(f)
                if k is None:
                    k=len(scores)
                    ids[f]=k
                    scores.append(0); marks.append(0); movable.append(0)
                    fixed_scores.append(0); fixed_tags.append(0)
                tag=newest-pos
                mark=1<<(tag-1)
                scores[k]+=weight
                marks[k]|=mark
                if j<0:
                    fixed_scores[k]+=weight
                    fixed_tags[k]=tag
                else:
                    movable[k]|=group_bit
                    entry=updates.get(k)
                    if entry is None:
                        updates[k]=[weight,mark]
                    else:
                        entry[0]+=weight
                        entry[1]|=mark
        self.ids=ids
        self.p=ids[target]
        self.scores=scores
        self.marks=marks
        self.movable=movable
        self.changes=[[(file,score,bits) for file,(score,bits) in pairs.items()] for pairs in contributions]
        self.keys=[score*self.stride+m.bit_length() for score,m in zip(scores,marks)]
        self.pinned=[score*self.stride+tag for score,tag in zip(fixed_scores,fixed_tags)]
        self.rivals=sorted((r for r in range(len(self.keys)) if r!=self.p),key=self.keys.__getitem__,reverse=True)

    def impossible(self):
        target_max=self.keys[self.p]
        target_min=self.pinned[self.p]
        stronger=0
        possible_leader=False
        for r in self.rivals:
            if self.pinned[r]>target_max:
                stronger+=1
                if stronger==2:
                    return True
            if self.keys[r]>target_min:
                possible_leader=True
        return not possible_leader

    def move(self,to):
        diff=self.dropped^to
        self.dropped=to
        scores,marks,keys=self.scores,self.marks,self.keys
        while diff:
            b=diff & -diff
            diff ^= b
            sign=-1 if b & to else 1
            for f,delta,bits in self.changes[b.bit_length()-1]:
                scores[f]+=sign*delta
                marks[f]^=bits
                keys[f]=scores[f]*self.stride+marks[f].bit_length()
