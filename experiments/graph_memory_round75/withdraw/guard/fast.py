"""Check exact ordered boundary certificates before locally re-sorting either top three."""
from itertools import islice


class Guard:
    def __init__(self,index,blend):
        self.index=index
        self.blend=blend
        self.views=[tuple(index.freq[:3]),tuple(index.text[:3])]
        self.leaders=[frozenset(view) for view in self.views]
        self.base=(*self.views,blend(*self.views))

    def answer(self,number,explain=False):
        idx=self.index
        changed=idx.edits[number]
        cache={}
        def new(p):
            if p not in cache:
                cache[p]=idx.keys(p,number)
            return cache[p]

        def unchanged(i,original,keys):
            winners=self.views[i]
            leaders=self.leaders[i]
            if not winners:
                return True
            hits=not leaders.isdisjoint(changed)
            if i==0 and not hits:
                return True  # a surviving changed outsider loses one frequency vote
            if hits:
                current=[new(p)[i] if p in changed else keys[p] for p in winners]
                if any(k is None for k in current) or any(x>=y for x,y in zip(current,current[1:])):
                    return False
                boundary=current[-1]
                if boundary>keys[winners[-1]]:
                    for k in range(len(winners),len(original)):
                        p=original[k]
                        if p not in changed:
                            if keys[p]<boundary:
                                return False
                            break
            else:
                boundary=keys[winners[-1]]
            for p in changed:
                if p in leaders:
                    continue
                if i==0 and keys[p]>=boundary:
                    continue
                if i==1 and keys[p]>=boundary:
                    tail=idx.tails[p]
                    # If the third card cannot increase the old maximum similarity,
                    # the candidate necessarily weakens by one frequency vote.
                    if len(tail)<3 or number not in (tail[0][0],tail[1][0]) or tail[2][1]<=max(tail[0][1],tail[1][1]):
                        continue
                updated=new(p)[i]
                if updated is not None and updated<boundary:
                    return False
            return True

        views=[]
        flags=[]
        for i,(order,keys) in enumerate(((idx.freq,idx.fk),(idx.text,idx.tk))):
            same=unchanged(i,order,keys)
            flags.append(same)
            if same:
                views.append(self.views[i])
            else:
                pool={p:keys[p] for p in islice((p for p in order if p not in changed),3)}
                for p in changed:
                    updated=new(p)[i]
                    if updated is not None:
                        pool[p]=updated
                views.append(tuple(sorted(pool,key=pool.__getitem__)[:3]))
        out=self.base if all(flags) else (views[0],views[1],self.blend(*views))
        return (out,flags,len(cache)) if explain else out
