"""A last-mention upper bound avoids predecessor comparisons for dominated updates."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"live"))
from online import H,K,DeadlineIndex,OnlineEncoder


class GuardedIndex(DeadlineIndex):
    def __init__(self,use_bound):
        super().__init__(H,K)
        self.use_bound=use_bound

    def add(self,event):
        self.time+=1
        if self.time-self.origin==2*self.h:
            self.origin+=self.h
            self.occurrences={p:bits>>self.h for p,bits in self.occurrences.items() if bits>>self.h}
            self.deadlines={p:t for p,t in self.deadlines.items() if t>=self.origin}
        _,paths=event
        for position,p in enumerate(paths):
            current=self.deadlines.get(p,-1)
            if position<self.k:
                deadline=self.time
            else:
                support=self.occurrences.get(p,0)
                if self.use_bound and (not support or self.origin+support.bit_length()-1<=current):
                    continue
                marks=[]
                for q in paths[:position]:
                    different=support & ~self.occurrences.get(q,0)
                    marks.append(self.origin+different.bit_length()-1 if different else -1)
                marks.sort()
                deadline=marks[self.k-1]
            if deadline>current:
                self.deadlines[p]=deadline
        flag=1<<(self.time-self.origin)
        for p in paths:
            self.occurrences[p]=self.occurrences.get(p,0)|flag


class GuardedEncoder(OnlineEncoder):
    def __init__(self,use_bound):
        super().__init__("tagged")
        self.use_bound=use_bound

    def append(self,sid,t,den,paths):
        if self.sid!=sid:
            assert t==0
            self.sid=sid
            self.last={}
            self.index=GuardedIndex(self.use_bound)
        return super().append(sid,t,den,paths)


def writer(name):
    if name in ("raw","tagged"):
        return OnlineEncoder(name)
    if name in ("off","guard"):
        return GuardedEncoder(name=="guard")
    raise ValueError(name)
