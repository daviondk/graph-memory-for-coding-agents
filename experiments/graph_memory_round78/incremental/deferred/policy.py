"""One stream API, shared rank solver, three materialization policies."""
from math import lcm
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from stream import Maintained


def batch_build(events):
    state=Maintained()
    state.scale=lcm(*(den for den,_ in events))
    final=len(events)-1
    for seq,(den,paths) in enumerate(events):
        weight=state.scale//den
        state.weights.append(weight)
        state.costs.append(max(1,len(paths)))
        state.positions+=len(paths)
        group_bit=1<<seq if seq<final else 0
        changes=[]
        for pos,path in enumerate(paths):
            k=state.ids.get(path)
            if k is None:
                k=len(state.scores)
                state.ids[path]=k
                state.scores.append(0)
                state.marks.append(0)
                state.movable.append(0)
            mark=1<<(state.positions-pos-1)
            state.scores[k]+=weight
            state.marks[k]|=mark
            state.movable[k]|=group_bit
            changes.append((k,mark))
        state.changes.append(changes)
    return state


class Batch:
    def __init__(self):
        self.events=[]

    def append(self,event):
        self.events.append(event)

    def query(self,target):
        return batch_build(self.events).query(target)


class Deferred:
    def __init__(self):
        self.pending=[]
        self.index=None

    def append(self,event):
        self.pending.append(event)

    def query(self,target):
        if self.index is None:
            self.index=batch_build(self.pending)
        else:
            for event in self.pending:
                self.index.append(event)
        self.pending.clear()
        return self.index.query(target)


ARMS={"E":Maintained,"B":Batch,"D":Deferred}
