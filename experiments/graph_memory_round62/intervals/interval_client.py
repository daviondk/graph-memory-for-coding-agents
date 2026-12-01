"""Additional information in the local client, without a change of remote scoring API."""
from heapq import nlargest
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"point_refill"))
from point import Partial, POST, Cursor, best, competitors, parse, vint
from certificates import record

ARMS=("threats","interval_only","birth_only","both","placebo")


def interval_targets(scores,base,extra,tie,k=8):
    if not base:
        return []
    lower_keys=[(v,tie[i],-i) for i,v in scores.items()]
    lower_keys.extend((d,tie[i],-i) for i,d in extra.items())
    threshold=nlargest(k,lower_keys)[-1]
    return sorted(i for i,d in extra.items() if (base+d,tie[i],-i)>threshold)


class IntervalClient(Partial):
    def __init__(self,budget,algorithm,width):
        super().__init__(budget,algorithm,width)
        self.has_mark=algorithm in ("both","birth_only","placebo")

    def frontier_mark(self,tie):
        if not self.has_mark:
            return None
        # The allocator assigns dense, permanent IDs starting at zero.
        assert not tie or (min(tie)==0 and max(tie)+1==len(tie))
        return len(tie)

    def store_entry(self,f,scores,base,extra,mark,refresh):
        if not self.has_mark:
            return super().store_entry(f,scores,base,extra,mark,refresh)
        if refresh:
            base=0 if len(scores)<self.width else min(scores.values())-1
        data=vint(mark)+record(self.method,scores,base,extra)
        self.cache.put((POST,f),data,refresh=refresh)
        self.work["bytes_encoded"]+=len(data)

    def unpack_entry(self,data):
        if not self.has_mark:
            return super().unpack_entry(data)
        cur=Cursor(data)
        mark=cur.number()
        return (*parse(self.method,data[cur.at:]),mark)

    def update(self,files):
        if not self.has_mark:
            return super().update(files)
        for f in files:
            data=self.cache.items.get((POST,f))
            if data is None:
                continue
            scores,b,extra,mark=self.unpack_entry(data)
            self.work["bytes_decoded_on_write"]+=len(data)
            for i in files:
                if i==f:
                    continue
                born=self.algorithm!="placebo" and i>=mark
                if i in scores or b==0 or born:
                    if born and i not in scores and b:
                        self.work["known_at_birth"]+=1
                    scores[i]=scores.get(i,0)+1
                else:
                    extra[i]=extra.get(i,0)+1
            self.store_entry(f,scores,b,extra,mark,False)

    def select_rivals(self,scores,base,extra,anchor,tie,prior):
        ranked,old=competitors(scores,base,extra,anchor,tie,prior)
        if self.algorithm not in ("both","interval_only") or not old:
            return ranked,old
        selected=interval_targets(scores,base,extra,tie)
        assert set(selected)<=set(old)
        self.work["excluded_by_lower_bound"]+=len(old)-len(selected)
        return ranked,selected
