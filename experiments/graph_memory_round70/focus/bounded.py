"""Exact top-k serving of the read-first background, verified against sealed predictions."""
from collections import Counter
import itertools
from iofiles import HERE,read,store


def touch(queue,p,limit):
    if p in queue:
        queue.remove(p)
    queue.insert(0,p)
    del queue[limit:]


class Bounded:
    def __init__(self,k):
        self.k=k
        self.rs=[]
        self.ss=[]
        self.skipped=0

    def search(self,paths):
        if len(self.rs)==self.k+1:
            self.skipped+=1
            return
        for p in reversed(paths):
            touch(self.ss,p,self.k+1)

    def opened(self,p):
        touch(self.rs,p,self.k+1)
        if len(self.rs)==self.k+1:
            self.ss.clear()
        assert len(self.rs)+len(self.ss)<=2*self.k+1

    def answer(self):
        return list(dict.fromkeys(self.rs[1:]+[p for p in self.ss if p not in self.rs]))[:self.k]


class Shared(Bounded):
    """Keep only the unvisited search suffix that can fill this episode's output."""
    def search(self,paths):
        capacity=self.k+1-len(self.rs)
        if not capacity:
            self.skipped+=1
            return
        for p in reversed(paths):
            if p not in self.rs:
                touch(self.ss,p,capacity)

    def opened(self,p):
        if p in self.ss:
            self.ss.remove(p)
        touch(self.rs,p,self.k+1)
        del self.ss[self.k+1-len(self.rs):]
        assert len(self.rs)+len(self.ss)<=self.k+1

def synthetic():
    paths=(1,2,3)
    choices=[("read",p) for p in paths]+[("search",p) for n in (1,2) for p in itertools.permutations(paths,n)]
    count=0
    for events in itertools.product(choices,repeat=4):
        for k in (1,2):
            window=Bounded(k)
            shared=Shared(k)
            reads,search=[],[]
            for kind,arg in events:
                if kind=="read":
                    reads=list(dict.fromkeys([arg]+reads))
                    window.opened(arg)
                    shared.opened(arg)
                else:
                    search=list(dict.fromkeys(list(arg)+search))
                    window.search(arg)
                    shared.search(arg)
                if reads:
                    expected=list(dict.fromkeys(reads[1:]+[p for p in search if p not in reads]))[:k]
                    assert window.answer()==shared.answer()==expected
                    count+=1
    return count


def panel_k(ep_bank,preds,k):
    stats=Counter()
    for sid,ep in ep_bank.items():
        window=Bounded(k)
        shared=Shared(k)
        previously_opened=set()
        found=set()
        ix=0
        for time,_,p,_ in ep["rs"]:
            while ix<len(ep["ss"]) and ep["ss"][ix][0]<time:
                paths=ep["ss"][ix][1]
                window.search(paths)
                shared.search(paths)
                found.update(paths)
                stats["incoming_search"]+=1
                ix+=1
            if previously_opened:
                assert window.answer()==shared.answer()==preds[sid][str(time)]["orders"]["background"][:k]
                stats["forecasts"]+=1
                full=len(found)+len(previously_opened)
                small=len(window.rs)+len(window.ss)
                stats["full_slots_sum"]+=full
                stats["bounded_slots_sum"]+=small
                shared_slots=len(shared.rs)+len(shared.ss)
                stats["shared_slots_sum"]+=shared_slots
                stats["shared_slots_max"]=max(stats["shared_slots_max"],shared_slots)
                stats["full_slots_max"]=max(stats["full_slots_max"],full)
                stats["bounded_slots_max"]=max(stats["bounded_slots_max"],small)
                stats["saturated"]+=len(window.rs)==k+1
            window.opened(p)
            shared.opened(p)
            previously_opened.add(p)
        # Only search observations that precede an actual opportunity incur costs in this tally.
        stats["skipped_search"]+=window.skipped
    return stats


if __name__=="__main__":
    bank=read(HERE/"streams.json.gz")
    forecasts=read(HERE/"predictions.json.gz")
    by_panel={p:{k:dict(panel_k(v,forecasts[p],k)) for k in (1,3,5)} for p,v in bank.items()}
    checks=synthetic()
    store(HERE/"bounded.json",dict(exhaustive_prefix_queries=checks,by_panel=by_panel))
    print("Synthetic",checks,"natural",sum(g["forecasts"] for v in by_panel.values() for g in v.values()))
