"""Forward-only queues and receipts. The serving object never obtains the historical full body."""
from memory import ColdIndex,insert,winner_state

class OnlineWindow:
    def __init__(self,width,bounded_reads=False):
        self.width=width
        self.bounded_reads=bounded_reads
        self.hot=()
        self.cold=ColdIndex()
        self.sizes={}
    def append(self,incoming):
        if len(self.hot)==3:
            dropped=self.hot[0].id
            self.cold.expire(dropped)
            if self.bounded_reads:
                self.sizes.pop(dropped)
            # All survivor-only masks were already valid old masks.
            self.hot=winner_state(self.hot[1:],self.width)
        hot=self.hot
        permitted=frozenset(e.id for e in hot if not self.bounded_reads or len(e.entries)<self.sizes[e.id])
        checks=[]
        def lookup(p,ids):
            ids=permitted & ids
            if not ids:
                return ()
            found=self.cold.lookup(p,ids);checks.append((p,tuple(found)))
            return found
        _,new=insert(hot,incoming,self.width,lookup)
        self.hot=new
        # The producer indexes the newly observed list after old-state serving has completed.
        self.cold.add(incoming)
        if self.bounded_reads:
            self.sizes[incoming.id]=len(incoming.entries)
        return checks
