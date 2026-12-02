"""Minimum event certificates for top-k under positive source-uniform votes."""
from itertools import combinations

def options(events,file,k):
    """For each latest supporting event, solve partial set cover over its predecessors."""
    previous=[]
    possible=[]
    for ident,_,paths in events:
        if file not in paths:
            continue
        rivals=set(paths[:paths.index(file)])
        # Event order is chronological. All following operations preserve IDs and original source lists.
        covers={old_id:rivals-old_paths for old_id,old_paths in previous}
        available=set().union(*covers.values()) if covers else set()
        if len(rivals-available)<k:
            canonical=tuple(covers)+(ident,)
            exact=None
            for n in range(len(previous)+1):
                for ids in combinations(covers,n):
                    left=rivals.copy()
                    for i in ids:
                        left-=covers[i]
                    if len(left)<k:
                        exact=ids+(ident,)
                        break
                if exact:
                    break
            assert exact is not None
            left=rivals.copy()
            greedy=[]
            while len(left)>=k:
                best=max(covers,key=lambda i:(len(left&covers[i]),-i))
                assert left&covers[best]
                left-=covers[best]
                greedy.append(best)
            possible.append(dict(latest=ident,canonical=canonical,greedy=tuple(sorted(greedy))+(ident,),exact=exact))
        previous.append((ident,set(paths)))
    return possible

def choose(options):
    return {m:min((s[m] for s in options),key=lambda ids:(len(ids),ids)) for m in ("canonical","greedy","exact")}

def adversarial():
    # Earlier receipts omit respectively the three sets {1,2,3,4}, {1,2,5}, {3,4,6}.
    # The last receipt puts all six plus two permanent rivals ahead of target 99.
    events=[
        (10,5,[7,8,5,6,99]),
        (20,6,[7,8,3,4,6,99]),
        (30,6,[7,8,1,2,5,99]),
        (40,9,[7,8,1,2,3,4,5,6,99])]
    opts=options(events,99,3)
    fixed=next(x for x in opts if x["latest"]==40)
    assert fixed["exact"]==(20,30,40) and fixed["greedy"]==(10,20,30,40)
    return dict(events=events,file=99,k=3,fixed=fixed,global_free_latest=choose(opts))

def adversarial_free_latest():
    # Earlier sources share three additional predecessors, absent in the final source.
    # No earlier event can be the latest supporting event of any top-3 certificate.
    original=adversarial()
    events=[]
    for i,d,paths in original["events"]:
        modified=[101,102,103]+paths if i!=40 else paths
        events.append((i,len(modified),modified))
    choices=options(events,99,3)
    assert len(choices)==1 and choices[0]["latest"]==40
    free=choose(choices)
    assert len(free["exact"])==3 and len(free["greedy"])==4
    return dict(events=events,file=99,k=3,fixed=choices[0],global_free_latest=free)
