"""Minimum event-to-file edges for all ordered prefix queries after event withdrawal."""
from dataclasses import dataclass
from math import lcm


def oracle(events, active, width):
    """Integer vote totals and source-order tiebreak; event denominators never change."""
    if width == 0:
        return ()
    factor = lcm(*(den for den, _ in events))
    votes = {}
    for i in reversed(range(len(events))):
        if active & (1 << i):
            den, paths = events[i]
            for p in paths:
                votes[p] = votes.get(p, 0) + factor//den
    return tuple(sorted(votes,key=votes.__getitem__,reverse=True)[:width])


def all_answers(events,width):
    return tuple(oracle(events,mask,width) for mask in range(1<<len(events)))


def keep_paths(events,paths):
    return tuple((den,tuple(p for p in members if p in paths)) for den,members in events)


def total_edges(events):
    return sum(len(members) for _,members in events)


def remove_edges(events,by_file):
    return tuple((den,tuple(p for p in members if by_file.get(p,0)&(1<<i)))
                 for i,(den,members) in enumerate(events))


@dataclass
class Solution:
    events: tuple
    lower: int
    upper: int
    exact: bool
    visited: int
    addresses: int


def solve(events,width,limit=200000):
    return solve_family(events,width,range(1<<len(events)),limit)


def solve_family(events,width,active_masks,limit=200000):
    """Preserve the ranked prefix for precisely the declared family of active sources."""
    masks=sorted(set(active_masks))
    if any(mask<0 or mask>=(1<<len(events)) for mask in masks):
        raise ValueError("An active source is outside the graph")
    targets={mask:oracle(events,mask,width) for mask in masks}
    members=sorted({p for target in targets.values() for p in target})
    if not members:
        empty=keep_paths(events,set())
        return Solution(empty,0,0,True,0,0)
    atoms={p:sum(1<<i for i,(_,group) in enumerate(events) if p in group) for p in members}
    multiplier=lcm(*(den for den,_ in events))
    weights=[multiplier//den for den,_ in events]
    positions=[{p:i for i,p in enumerate(paths)} for _,paths in events]
    # These are stable original positions. Subsequence deletions preserve their comparisons.
    keys={}
    domains={}
    for p in members:
        dom=[]
        for selection in range(1,1<<len(events)):
            if selection & ~atoms[p]:
                continue
            keys[p,selection]={}
            allowed=True
            for active,winners in targets.items():
                used=selection&active
                if used:
                    newest=used.bit_length()-1
                    score=sum(w for i,w in enumerate(weights) if used&(1<<i))
                    key=(-score,-newest,positions[newest][p])
                else:
                    key=(0,0,0)
                keys[p,selection][active]=key
                if (p in winners and not used) or (p not in winners and len(winners)<width and used):
                    allowed=False
            if allowed:
                dom.append(selection)
        domains[p]=sorted(dom,key=lambda b:(b.bit_count(),b))
        assert atoms[p] in domains[p]

    # Requiring only adjacent winners, and the final winner against all outside candidates,
    # yields exactly the observed prefix. A zero score always sorts after a positive one.
    comparisons={}
    for active,won in targets.items():
        if not won:
            continue
        required=list(zip(won[:-1],won[1:]))
        required.extend((won[-1],other) for other in members if other not in won)
        for a,b in required:
            comparisons.setdefault((a,b),set()).add(active)
    def compatible(a,sa,b,sb):
        av,bv=keys[a,sa],keys[b,sb]
        return (all(av[m]<bv[m] for m in comparisons.get((a,b),())) and
                all(bv[m]<av[m] for m in comparisons.get((b,a),())))

    pairs={}
    for ix,a in enumerate(members):
        for b in members[ix+1:]:
            good={(sa,sb) for sa in domains[a] for sb in domains[b] if compatible(a,sa,b,sb)}
            pairs[a,b]=good
            pairs[b,a]={(sb,sa) for sa,sb in good}
    lower=sum(min(s.bit_count() for s in domain) for domain in domains.values())
    best=dict(atoms)
    bound=sum(s.bit_count() for s in best.values())
    visits=0
    capped=False

    def explore(fixed,remaining,cost):
        nonlocal visits,capped,best,bound
        if cost+sum(min(s.bit_count() for s in dom) for dom in remaining.values())>=bound:
            return
        if not remaining:
            best=dict(fixed)
            bound=cost
            return
        p=min(remaining,key=lambda n:(len(remaining[n]),n))
        for selection in remaining[p]:
            if visits>=limit:
                capped=True
                return
            visits+=1
            rest={q:[s for s in dom if (selection,s) in pairs[p,q]]
                  for q,dom in remaining.items() if q!=p}
            if all(rest.values()):
                fixed[p]=selection
                explore(fixed,rest,cost+selection.bit_count())
                del fixed[p]
            if bound==lower:
                return
    explore({},domains,0)
    output=remove_edges(events,best)
    assert total_edges(output)==bound
    assert all(oracle(output,mask,width)==answer for mask,answer in targets.items())
    exact=(not capped) or bound==lower
    return Solution(output,bound if exact else lower,bound,exact,visits,len(members))
