"""Exact ordered top-three maintenance on positive append-only search result sets."""
from collections import Counter
from fractions import Fraction
from heapq import nlargest
from itertools import chain


def varint_size(number):
    return max(1,(number.bit_length()+6)//7)


def frame_size(paths):
    return varint_size(len(paths)) + sum(varint_size(p) for p in paths)


def row_size(path,key):
    score,last = key
    return sum(map(varint_size,(path,score.numerator,score.denominator,last)))


class Meter:
    """Logical access costs. A resident row is charged at its exact integer field lengths."""
    def __init__(self):
        self.ops = Counter()
        self.reads = Counter()
        self.writes = Counter()
        self.current = Counter()
        self.peak_state = 0
        self.peak_with_scratch = 0

    def read(self,label,n):
        self.ops[label] += 1
        self.reads[label] += n

    def write(self,label,n):
        self.ops[label] += 1
        self.writes[label] += n

    def adjust(self,kind,delta):
        self.current[kind] += delta
        permanent = self.current["journal"] + self.current["scores"] + self.current["frontier"]
        self.peak_state = max(self.peak_state,permanent)
        self.peak_with_scratch = max(self.peak_with_scratch,permanent+self.current["scratch"])

    def report(self):
        return dict(ops=dict(self.ops),reads=dict(self.reads),writes=dict(self.writes),
                    peak_state=self.peak_state,peak_with_scratch=self.peak_with_scratch)


class MeteredTable(dict):
    def __init__(self,meter,name):
        super().__init__()
        self.meter = meter
        self.name = name

    def get(self,path):
        record = super().get(path)
        if record is None:
            self.meter.read("row_miss",varint_size(path))
        else:
            self.meter.read("row_hit",row_size(path,record))
        return record

    def __getitem__(self,path):
        record = super().__getitem__(path)
        self.meter.read("row_hit",row_size(path,record))
        return record

    def __setitem__(self,path,key):
        # Inspect the old encoded length solely for peak accounting; the algorithm does not fetch it again.
        old = super().get(path)
        size = row_size(path,key)
        self.meter.write("row_write",size)
        self.meter.adjust(self.name,size-(row_size(path,old) if old else 0))
        super().__setitem__(path,key)


def add_votes(table,paths,before):
    weight = Fraction(1,len(paths))
    after = before+len(paths)
    for pos,path in enumerate(paths):
        old = table.get(path)
        table[path] = (old[0]+weight if old else weight,after-pos)
    return after


def select(table,candidates,meter):
    if meter is not None:
        candidates = tuple(candidates)
        meter.ops["selection_candidates"] += len(candidates)
    return tuple(nlargest(3,candidates,key=table.__getitem__))


class Replay:
    def __init__(self,meter=None):
        self.log = []
        self.meter = meter

    def step(self,paths):
        self.log.append(list(paths))
        meter = self.meter
        if meter is not None:
            size = frame_size(paths)
            meter.write("journal_write",size)
            meter.adjust("journal",size)
        table = {} if meter is None else MeteredTable(meter,"scratch")
        before = 0
        for event in self.log:
            if meter is not None:
                meter.read("journal_read",frame_size(event))
            before = add_votes(table,event,before)
        answer = select(table,table,meter)
        if meter is not None:
            meter.adjust("scratch",-meter.current["scratch"])
        return answer


class Global:
    def __init__(self,meter=None):
        self.table = {} if meter is None else MeteredTable(meter,"scores")
        self.before = 0
        self.meter = meter

    def step(self,paths):
        self.before = add_votes(self.table,paths,self.before)
        return select(self.table,self.table,self.meter)


class Frontier(Global):
    def __init__(self,meter=None):
        super().__init__(meter)
        self.top = ()

    def step(self,paths):
        previous_end = self.before
        self.before = add_votes(self.table,paths,previous_end)
        if self.meter is not None and self.top:
            self.meter.read("frontier_read",frame_size(self.top))
        # The last tag exceeds previous_end precisely for paths present in this update.
        untouched = (p for p in self.top if self.table[p][1] <= previous_end)
        self.top = select(self.table,chain(paths,untouched),self.meter)
        if self.meter is not None:
            size = frame_size(self.top)
            self.meter.write("frontier_write",size)
            self.meter.adjust("frontier",size-self.meter.current["frontier"])
        return self.top


PLANS = {"Replay":Replay,"Global":Global,"Frontier":Frontier}


def session(implementation,events,meter=None):
    state = implementation(meter)
    answers = []
    for paths in events:
        if meter is not None:
            meter.read("input_frame",frame_size(paths))
            meter.ops["new_mentions"] += len(paths)
        result = state.step(paths)
        answers.append(result)
        if meter is not None:
            meter.write("output_frame",frame_size(result))
    return answers
