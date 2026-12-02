"""Maintain source-local output candidates for every top-k replay of an H-event stream."""
from collections import Counter, deque
from math import lcm


class StreamMemory:
    def __init__(self, horizon,k):
        assert horizon>0 and k>0
        self.horizon = horizon
        self.k = k
        self.next_time = 0
        self.rows = deque()
        self.members = {}
        self.work = Counter()

    def chronological(self,ring,first):
        offset = first % self.horizon
        return ((ring>>offset)|(ring<<(self.horizon-offset))) & ((1<<self.horizon)-1)

    def append(self, ids):
        assert ids and len(ids)==len(set(ids))
        t=self.next_time
        bit=1<<(t%self.horizon)
        if len(self.rows)==self.horizon:
            old, expired, _ = self.rows.popleft()
            assert old==t-self.horizon
            for p in expired:
                shorter=self.members[p]&~bit
                if shorter:
                    self.members[p]=shorter
                else:
                    del self.members[p]
            self.work["expired_address_visits"]+=len(expired)
            self.work["evictions"]+=1
        first=max(0,t-self.horizon+1)
        # One lookup per incoming address, including addresses with no prior record.
        before=[self.chronological(self.members.get(p,0),first) for p in ids]
        entries=[]
        for i,p in enumerate(ids):
            if i<self.k:
                deadline=t
            else:
                # The k-th smallest last event that supports p but not its predecessor q.
                # Zero.bit_length() == 0 encodes a distinction strictly before the window.
                d=sorted((before[i]&~prev).bit_length() for prev in before[:i])[self.k-1]
                deadline=first+d-1
                self.work["pair_tests"]+=i
            if deadline>=first:
                entries.append((p,deadline))
            self.members[p]=self.members.get(p,0)|bit
        self.work["incoming_addresses"]+=len(ids)
        self.work["compiled_rows"]+=1
        self.rows.append((t,tuple(ids),entries))
        self.next_time+=1

    def snapshot(self):
        first=self.rows[0][0]
        anchors=[[p for p,deadline in entries if deadline>=first] for _,_,entries in self.rows]
        live={p for ps in anchors for p in ps}
        masks={p:self.chronological(self.members[p],first) for p in live}
        widths=[len(ids) for _,ids,_ in self.rows]
        return dict(widths=widths,anchors=anchors,masks=masks,k=self.k)


def prepare(hot):
    unit=lcm(*hot["widths"])
    return [unit//d for d in hot["widths"]]


def recommend(hot,weights,active):
    # Sparse output rows give the tie order. All original occurrences give the exact score.
    candidates=[]
    for j in reversed(range(len(weights))):
        if not active&(1<<j):
            continue
        for p in hot["anchors"][j]:
            remaining=hot["masks"][p]&active
            if remaining.bit_length()!=j+1:
                continue
            vote=0
            while remaining:
                bit=remaining&-remaining
                vote+=weights[bit.bit_length()-1]
                remaining^=bit
            candidates.append((p,vote))
    candidates.sort(key=lambda pair:pair[1],reverse=True)
    return [p for p,_ in candidates[:hot["k"]]]
