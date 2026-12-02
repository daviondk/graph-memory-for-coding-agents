"""Cold minimum-withdrawal plans. No precomputed rankings, world masks, or cached index."""
from collections import deque
import sys
from panel75 import R73
sys.path.insert(0,str(R73/"bitmap"))
from operators import Index,bitmap,greater,slices
from panel import prepare,reference
ARMS=("cardinality","directed","target_bits","all_bits","all_bits_unconditional")

def layers(g):
    """Fixed cardinality ascending. Gosper's transition is constant-space per mask."""
    yield 0
    limit=1<<g
    for degree in range(1,g+1):
        m=(1<<degree)-1
        while m<limit:
            yield m
            low=m&-m;following=m+low
            m=following|(((m^following)//low)>>2)
def nearest(worlds,g):
    if not worlds:return None
    all_on=(1<<g)-1
    if worlds.bit_count()<=64:
        fastest=None;distance=g+1
        while worlds:
            one=worlds&-worlds;dropped=all_on^(one.bit_length()-1)
            count=dropped.bit_count()
            if count<distance:fastest=dropped;distance=count
            worlds^=one
        return fastest
    data=worlds.to_bytes(((1<<g)+7)//8,"little")
    for dropped in layers(g):
        active=all_on^dropped
        if data[active//8] & (1<<(active%8)):return dropped
    raise AssertionError("nonempty bitmap")
class World:
    def __init__(self,events,fixed,groups,target):
        index=Index(events,fixed,groups);p=index.ids[target]
        self.index=index;self.p=p;self.g=len(groups);self.all=(1<<len(groups))-1
        scores,marks,_=index.state(index.all_groups)
        stride=max(index.last)+1
        self.scores=scores;self.marks=marks;self.stride=stride;self.dropped=0
        self.keys=[s*stride+index.tags[i][m.bit_length()] for i,(s,m) in enumerate(zip(scores,marks))]
        self.movable=[0]*len(self.keys)
        for group,changes in enumerate(index.changes[1:]):
            for f,_,_ in changes:self.movable[f]|=1<<group
        self.rivals=sorted((r for r in range(len(self.keys)) if r!=p),key=self.keys.__getitem__,reverse=True)
    def impossible(self):
        p=self.p;idx=self.index;stride=self.stride
        target_max=self.keys[p];target_min=idx.score[0][p]*stride+idx.tag[0][p]
        stronger=0;could_lead=False
        for r in self.rivals:
            if idx.score[0][r]*stride+idx.tag[0][r]>target_max:
                stronger+=1
                if stronger==2:return True
            if self.keys[r]>target_min:could_lead=True
        return not could_lead
    def move(self,to):
        diff=self.dropped^to;self.dropped=to
        keys=self.keys;marks=self.marks;scores=self.scores
        tags=self.index.tags;stride=self.stride
        while diff:
            b=diff&-diff;j=b.bit_length();diff^=b
            sign=-1 if b & to else 1
            for addr,delta,mark in self.index.changes[j]:
                scores[addr]+=sign*delta;marks[addr]^=mark
                keys[addr]=scores[addr]*stride+tags[addr][marks[addr].bit_length()]
    def second(self):
        key=self.keys[self.p]
        if not key:return False
        found=False
        for addr in self.rivals:
            if self.keys[addr]>key:
                if found:return False
                found=True
        return found
    def leading(self):
        hi=lo=0;winner=runner=-1
        for r,key in enumerate(self.keys):
            if key>hi:hi,lo,winner,runner=key,hi,r,winner
            elif key>lo:lo,runner=key,r
        return winner,runner
def directed(w,stats):
    todo=deque([0]);seen=bytearray(w.all+1);seen[0]=1
    while todo:
        d=todo.popleft()
        if stats is not None:stats["tested"]+=1
        w.move(d)
        if not w.keys[w.p]:continue
        hi,lo=w.leading()
        if lo==w.p:return d
        links=w.movable[hi] if hi==w.p else w.movable[hi]|(w.movable[lo] if lo>=0 else 0)
        allowed=(w.all^d)&links
        while allowed:
            bit=allowed&-allowed;child=d|bit;allowed^=bit
            if not seen[child]:seen[child]=1;todo.append(child)
    return None
def cardinality(w,stats):
    for d in layers(w.g):
        if stats is not None:stats["tested"]+=1
        w.move(d)
        if w.second():return d
    return None
def all_map(idx,g):
    rows=list(slices(idx,g));best=[0]*len(rows[0][0]);second=best.copy()
    for row,_ in rows:
        swap=greater(row,best);lower=[]
        for i,(high,new) in enumerate(zip(best,row)):
            delta=(high^new)&swap;best[i]=high^delta;lower.append(new^delta)
        update=greater(lower,second)
        second=[v^((v^other)&update) for v,other in zip(second,lower)]
    maps=[]
    for row,present in rows:
        diff=0
        for a,b in zip(row,second):diff|=a^b
        maps.append(present&~diff)
    return maps
def target_map(idx,g,p):
    rows=list(slices(idx,g));target,present=rows[p]
    once=twice=0
    for q,(key,_) in enumerate(rows):
        if q==p:continue
        above=greater(key,target)
        twice|=above&once;once|=above
    return present&once&~twice
def query(events,fixed,groups,p,mode,stats=None):
    if mode=="all_bits_unconditional":
        if stats is not None:stats["built_worlds"]=1<<len(groups)
        return nearest(bitmap(events,fixed,groups)[p],len(groups))
    state=World(events,fixed,groups,p)
    if state.second():
        if stats is not None:stats["already_second"]=1
        return 0
    if state.impossible():
        if stats is not None:stats["elementary_impossible"]=1
        return None
    if mode=="cardinality":return cardinality(state,stats)
    if mode=="directed":return directed(state,stats)
    if stats is not None:stats["built_worlds"]=1<<state.g
    if mode=="target_bits":support=target_map(state.index,state.g,state.p)
    elif mode=="all_bits":support=all_map(state.index,state.g)[state.p]
    else:raise ValueError(mode)
    return nearest(support,state.g)
def verify(w,answers):
    e,f,g,p=(w[k] for k in ("events","fixed","groups","target"))
    all_on=(1<<len(g))-1;oracle=None;support=0
    prepared=prepare(e);active=[f]
    for group in g:active += [m|group for m in active]
    ranks={}
    for mask,obs in enumerate(active):
        ordering=reference(prepared,obs)
        if len(ordering)>1 and ordering[1]==p:
            n=(all_on^mask).bit_count();oracle=n if oracle is None else min(oracle,n);support|=1<<mask
    assert bitmap(e,f,g)[p]==support
    for method,witness in answers.items():
        assert (witness is None)==(oracle is None),(w["sha"],method,oracle,witness)
        if witness is not None:
            assert witness.bit_count()==oracle and (support>>(all_on^witness))&1,(w["sha"],method)
    return oracle
