"""Serving state for online insertion. Absolute addresses are scoped to one fixed base ranking."""
from collections import Counter,defaultdict
from dataclasses import dataclass
from math import lcm

SCALE=lcm(*range(1,21))

@dataclass(frozen=True)
class Event:
    id:int
    denominator:int
    entries:tuple  # (original within-event position, candidate address)
    @classmethod
    def from_list(cls,ident,den,paths):
        assert 1<=den<=20 and len(paths)<=den and len(set(paths))==len(paths)
        return cls(ident,den,tuple(enumerate(paths)))

def choice(events,ids,width):
    scores=defaultdict(int);first={}
    for e in reversed(events):
        if e.id in ids:
            for pos,p in e.entries:
                scores[p]+=SCALE//e.denominator
                first.setdefault(p,(-e.id,pos))
    return tuple(sorted(scores,key=lambda p:(-scores[p],first[p]))[:width])

def memberships(events):
    return sum(len(e.entries) for e in events)

def take(events,allow):
    return tuple(Event(e.id,e.denominator,tuple((i,p) for i,p in e.entries if p in allow)) for e in events)

def family(events):
    return [frozenset(e.id for j,e in enumerate(events) if mask&(1<<j)) for mask in range(1<<len(events))]

def winner_state(events,width):
    winners={p for active in family(events) for p in choice(events,active,width)}
    return take(events,winners)

class ColdIndex:
    """The updater receives only lookup; the producer maintains inverted postings independently."""
    def __init__(self,record_queries=False):
        self.record_queries=record_queries
        self.by_path=defaultdict(dict)
        self.by_event={}
        self.queries=[]
    def add(self,event):
        assert event.id not in self.by_event
        self.by_event[event.id]=tuple(p for _,p in event.entries)
        for pos,p in event.entries:
            self.by_path[p][event.id]=pos
    def expire(self,ident):
        for p in self.by_event.pop(ident):
            del self.by_path[p][ident]
            if not self.by_path[p]:
                del self.by_path[p]
    def lookup(self,p,allowed):
        postings=[(i,pos) for i,pos in self.by_path.get(p,{}).items() if i in allowed]
        if self.record_queries:
            self.queries.append((p,tuple(postings)))
        return postings

def insert(hot,incoming,width,lookup):
    prior_ids=frozenset(e.id for e in hot)
    assert incoming.id not in prior_ids and all(e.id<incoming.id for e in hot)
    covered={p for e in hot for _,p in e.entries}
    old_copy={e.id:list(e.entries) for e in hot}
    if width and prior_ids:
        for _,p in incoming.entries:
            if p not in covered:
                for ident,pos in lookup(p,prior_ids):
                    old_copy[ident].append((pos,p))
    old=tuple(Event(e.id,e.denominator,tuple(sorted(old_copy[e.id]))) for e in hot)
    available=old+(incoming,)
    return available,winner_state(available,width)
