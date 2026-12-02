"""Exact ordered top-three maintenance for FIFO expiration of whole search frames."""
from collections import deque
from fractions import Fraction
from heapq import nlargest
from math import lcm

SCALE = lcm(*range(1,17))
BOTTOM = (0,0,-1)


def weight(width):
    return SCALE//width if SCALE%width==0 else Fraction(SCALE,width)


class CountMap(dict):
    def __init__(self,meter,label):
        super().__init__()
        self.meter,self.label=meter,label

    def get(self,k,default=None):
        self.meter[self.label+"_read"]+=1
        return super().get(k,default)

    def __getitem__(self,k):
        self.meter[self.label+"_read"]+=1
        return super().__getitem__(k)

    def __setitem__(self,k,v):
        self.meter[self.label+"_write"]+=1
        return super().__setitem__(k,v)

    def __delitem__(self,k):
        self.meter[self.label+"_delete"]+=1
        return super().__delitem__(k)

    def pop(self,k,default):
        self.meter[self.label+"_read"]+=1
        if k in self:
            self.meter[self.label+"_delete"]+=1
        return super().pop(k,default)

    def values(self):
        self.meter[self.label+"_read"]+=len(self)
        return super().values()

    def items(self):
        self.meter[self.label+"_read"]+=len(self)
        return super().items()


class CountHeap(list):
    def __init__(self,meter):
        super().__init__()
        self.meter=meter

    def __getitem__(self,i):
        self.meter["heap_read"]+=1
        return super().__getitem__(i)

    def __setitem__(self,i,row):
        self.meter["heap_write"]+=1
        return super().__setitem__(i,row)

    def append(self,row):
        self.meter["heap_write"]+=1
        super().append(row)

    def pop(self):
        self.meter["heap_read"]+=1
        self.meter["heap_delete"]+=1
        return super().pop()


def table(meter,name):
    return {} if meter is None else CountMap(meter,name)


class Window:
    def __init__(self,w,meter=None):
        self.window=w
        self.queue=deque()
        self.end=0
        self.meter=meter

    def step(self,paths):
        old=self.queue.popleft() if len(self.queue)==self.window else None
        self.end+=len(paths)
        frame=(paths,weight(len(paths)),self.end)
        self.queue.append(frame)
        if self.meter is not None:
            self.meter["queue_write"]+=1
            self.meter["input_mentions"]+=len(paths)
            if old:
                self.meter["queue_expire_read"]+=1
                self.meter["queue_delete"]+=1
                self.meter["expired_mentions"]+=len(old[0])
        return self.update(old,frame)


def insert_frame(rows,frame):
    paths,v,end=frame
    for pos,p in enumerate(paths):
        earlier=rows.get(p)
        rows[p]=(earlier[0]+v if earlier else v,end-pos,p)


def three(rows):
    return tuple(entry[2] for entry in nlargest(3,rows.values()))


class Replay(Window):
    def update(self,old,frame):
        rows=table(self.meter,"row")
        for item in self.queue:
            insert_frame(rows,item)
        if self.meter is not None:
            self.meter["queue_replay_read"]+=len(self.queue)
            self.meter["replay_mentions"]+=sum(len(s[0]) for s in self.queue)
            self.meter["full_scans"]+=1
            self.meter["full_scan_rows"]+=len(rows)
        return three(rows)


class Scan(Window):
    def __init__(self,w,meter=None):
        super().__init__(w,meter)
        self.rows=table(meter,"row")

    def update(self,old,frame):
        rows=self.rows
        if old is not None:
            paths,v,_=old
            for p in paths:
                record=rows[p]
                score=record[0]-v
                if score:
                    rows[p]=(score,record[1],p)
                else:
                    del rows[p]
        insert_frame(rows,frame)
        if self.meter is not None:
            self.meter["full_scans"]+=1
            self.meter["full_scan_rows"]+=len(rows)
        return three(rows)


class Heap(Window):
    def __init__(self,w,meter=None):
        super().__init__(w,meter)
        self.heap=[] if meter is None else CountHeap(meter)
        self.location=table(meter,"locator")

    def up(self,slot,row):
        heap,loc=self.heap,self.location
        while slot:
            parent=(slot-1)//2
            above=heap[parent]
            if above >= row:
                break
            heap[slot]=above
            loc[above[2]]=slot
            slot=parent
        heap[slot]=row
        loc[row[2]]=slot

    def down(self,slot,row):
        heap,loc=self.heap,self.location
        n=len(heap)
        while 2*slot+1<n:
            child=2*slot+1
            below=heap[child]
            if child+1<n:
                right=heap[child+1]
                if right>below:
                    child+=1
                    below=right
            if below<=row:
                break
            heap[slot]=below
            loc[below[2]]=slot
            slot=child
        heap[slot]=row
        loc[row[2]]=slot

    def add(self,p,v,tag):
        slot=self.location.get(p)
        if slot is None:
            row=(v,tag,p)
            slot=len(self.heap)
            self.heap.append(row)
        else:
            row=(self.heap[slot][0]+v,tag,p)
        self.up(slot,row)

    def expire(self,p,v):
        slot=self.location[p]
        old=self.heap[slot]
        score=old[0]-v
        if score:
            self.down(slot,(score,old[1],p))
            return
        del self.location[p]
        replacement=self.heap.pop()
        if slot==len(self.heap):
            return
        if slot and replacement>self.heap[(slot-1)//2]:
            self.up(slot,replacement)
        else:
            self.down(slot,replacement)

    def leaders(self):
        heap=self.heap
        n=len(heap)
        if n<3:
            return (heap[0][2],) if n==1 else (heap[0][2],heap[1][2])
        left,right=heap[1],heap[2]
        if left>right:
            winner,second,third=1,left,right
        else:
            winner,second,third=2,right,left
        child=2*winner+1
        if child<n:
            below=heap[child]
            if below>third:
                third=below
        if child+1<n:
            below=heap[child+1]
            if below>third:
                third=below
        return heap[0][2],second[2],third[2]

    def update(self,old,frame):
        if old is not None:
            for p in old[0]:
                self.expire(p,old[1])
        paths,v,end=frame
        for pos,p in enumerate(paths):
            self.add(p,v,end-pos)
        return self.leaders()


class CoalescedHeap(Heap):
    def update(self,old,frame):
        if old is None:
            return super().update(old,frame)
        paths,v,end=frame
        incoming=table(self.meter,"batch")
        for i,p in enumerate(paths):
            incoming[p]=end-i
        for p in old[0]:
            tag=incoming.pop(p,None)
            if tag is None:
                self.expire(p,old[1])
            else:
                slot=self.location[p]
                prior=self.heap[slot]
                score=prior[0] if v==old[1] else prior[0]-old[1]+v
                new=(score,tag,p)
                if new>=prior:
                    self.up(slot,new)
                else:
                    self.down(slot,new)
        for p,tag in incoming.items():
            self.add(p,v,tag)
        return self.leaders()


class Guard3(Scan):
    def __init__(self,w,meter=None):
        super().__init__(w,meter)
        self.winners=(BOTTOM,BOTTOM,BOTTOM)
        self.cap=BOTTOM

    def update(self,old,frame):
        rows=self.rows
        first,second,third=self.winners
        upper=self.cap
        affected=False
        if old is not None:
            for p in old[0]:
                prior=rows[p]
                if prior is first or prior is second or prior is third:
                    affected=True
                score=prior[0]-old[1]
                if score:
                    rows[p]=(score,prior[1],p)
                else:
                    del rows[p]
        if affected:
            present=[r for w in self.winners if w is not BOTTOM and (r:=rows.get(w[2])) is not None]
            present.sort(reverse=True)
            first,second,third=(present+[BOTTOM]*3)[:3]
        paths,v,end=frame
        for i,p in enumerate(paths):
            prior=rows.get(p)
            row=(prior[0]+v if prior else v,end-i,p)
            rows[p]=row
            if row<=third:
                if row>upper:
                    upper=row
                continue
            if prior is not first and prior is not second and prior is not third and third>upper:
                upper=third
            if row>first:
                if prior is not first:
                    if prior is not second:
                        third=second
                    second=first
                first=row
            elif row>second:
                if prior is not second:
                    third=second
                second=row
            else:
                third=row
        represented=3 if third is not BOTTOM else (2 if second is not BOTTOM else 1)
        if len(rows)==represented:
            upper=BOTTOM
        elif third<=upper:
            best=nlargest(4,rows.values())
            n=len(best)
            first,second,third=(best+[BOTTOM]*3)[:3]
            upper=best[3] if n>3 else BOTTOM
            if self.meter is not None:
                self.meter["full_scans"]+=1
                self.meter["full_scan_rows"]+=len(rows)
        self.winners=(first,second,third)
        self.cap=upper
        if self.meter is not None:
            self.meter["winner_read"]+=3
            self.meter["winner_write"]+=3
            self.meter["bound_read"]+=1
            self.meter["bound_write"]+=1
            self.meter["expiry_hit_winner"]+=affected
        if third is not BOTTOM:
            return first[2],second[2],third[2]
        return (first[2],) if second is BOTTOM else (first[2],second[2])


PLANS=dict(Replay=Replay,Scan=Scan,Heap=Heap,CoalescedHeap=CoalescedHeap,Guard3=Guard3)


def run(plan,events,w,meter=None):
    state=plan(w,meter)
    return [state.step(paths) for paths in events]
