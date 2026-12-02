"""Exact possible winners for every start of a bounded trailing time window."""
from collections import deque
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"reachability"))
from reach import PrefixIntersection,closure


class DeadlineIndex:
    def __init__(self,horizon,k):
        if horizon<1 or k<0:
            raise ValueError("Invalid horizon or depth")
        self.h=horizon
        self.k=k
        self.time=-1
        self.origin=0
        self.occurrences={}
        self.deadlines={}

    def add(self,event):
        self.time+=1
        if self.time-self.origin==2*self.h:
            self.origin+=self.h
            self.occurrences={p:bits>>self.h for p,bits in self.occurrences.items() if bits>>self.h}
            self.deadlines={p:t for p,t in self.deadlines.items() if t>=self.origin}
        if self.k==0:
            return
        _,paths=event
        for position,p in enumerate(paths):
            if position<self.k:
                deadline=self.time
            else:
                support=self.occurrences.get(p,0)
                marks=[]
                for q in paths[:position]:
                    different=support & ~self.occurrences.get(q,0)
                    marks.append(self.origin+different.bit_length()-1 if different else -1)
                marks.sort()
                deadline=marks[self.k-1]
            if deadline>self.deadlines.get(p,-1):
                self.deadlines[p]=deadline
        flag=1<<(self.time-self.origin)
        for p in paths:
            self.occurrences[p]=self.occurrences.get(p,0)|flag

    def get(self,length):
        if not 1<=length<=min(self.h,self.time+1):
            raise ValueError("Window is outside the retained horizon")
        left=self.time-length+1
        return {p for p,t in self.deadlines.items() if t>=left}

    def size(self):
        return dict(address_bitmaps=len(self.occurrences),address_deadlines=len(self.deadlines),
                    integer_bit_lengths=sum(m.bit_length() for m in self.occurrences.values()),
                    max_bitmap_bits=max((m.bit_length() for m in self.occurrences.values()),default=0))


class SuffixStates:
    """Strong exact baseline: update a separate incremental state for every live start time."""
    def __init__(self,horizon,k):
        self.states=deque(maxlen=horizon)
        self.k=k

    def add(self,event):
        self.states.append(PrefixIntersection(self.k))
        for state in self.states:
            state.add(event[1])

    def get(self,length):
        return set(self.states[-length].winners)

    def size(self):
        return dict(live_states=len(self.states),winner_ids=sum(len(s.winners) for s in self.states),
                    common_keys=sum(len(s.common) for s in self.states),
                    common_links=sum(sum(map(len,s.common.values())) for s in self.states))


class Rebuild:
    def __init__(self,horizon,k):
        self.events=deque(maxlen=horizon)
        self.k=k

    def add(self,event):
        self.events.append(event)

    def get(self,length):
        return closure(tuple(self.events)[-length:],self.k)

    def size(self):
        return dict(events=len(self.events),links=sum(len(ps) for _,ps in self.events))
