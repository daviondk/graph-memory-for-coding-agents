"""Generate a forecast before observing each current tool event, including for non-open turns."""
from collections import defaultdict,deque
from fractions import Fraction
from common import HERE, SEARCH, PROTOCOL, digest, read, write


def merge(*lists):
    return list(dict.fromkeys(x for items in lists for x in items))


def fused(windows, searches):
    # First appearance in the tie order is a deterministic secondary criterion.
    order = merge(*searches,windows)
    score = defaultdict(Fraction)
    for i, p in enumerate(windows, 1):
        score[p] += Fraction(1,i)
    for lag, items in enumerate(searches):
        for i,p in enumerate(items,1):
            score[p] += Fraction(1,(2**lag)*i)
    return sorted(order,key=lambda p:-score[p])


class Memory:
    def __init__(self):
        self.opened = {}
        self.current = None
        self.last = "other"
        self.searches = deque(maxlen=3)
        self.archive = {}

    def predict(self):
        mru = [p for p in reversed(self.opened) if p != self.current]
        searches = [[p for p in items if p != self.current] for items in self.searches]
        latest = searches[0] if searches else []
        first = merge(latest,mru)
        gate = self.last in SEARCH
        return dict(previous=self.current,last=self.last,mru=mru,search_only=latest,search_first=first,
                    immediate=first if gate else mru,reverse=merge(reversed(latest),mru) if gate else mru,
                    linear=fused(mru,searches[:1]),history=fused(mru,searches),
                    ceiling=merge(mru,[p for p in self.archive if p != self.current]))

    def consume(self,event):
        kind = event[0]
        if kind in SEARCH:
            self.searches.appendleft(event[1])
            self.archive.update(dict.fromkeys(event[1]))
        elif kind in ("open","window"):
            target = event[1]
            self.opened.pop(target,None)
            self.opened[target] = True
            self.current = target
        self.last = kind


def run(traces):
    logs = []
    for t in traces:
        mem = Memory()
        turns = []
        for event in t["events"]:
            turns.append(mem.predict())
            mem.consume(event)
        logs.append(turns)
    return logs


if __name__ == "__main__":
    assert digest(HERE/"PROTOCOL.md") == PROTOCOL
    write({"predictions.json.gz":run(read(HERE/"events.json.gz"))})
    write({"predictions-seal.json":{n:digest(HERE/n) for n in
           ("PROTOCOL.md","common.py","project.py","forecast.py","events.json.gz","projection.json","predictions.json.gz")}})
