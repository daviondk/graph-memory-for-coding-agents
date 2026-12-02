"""Exact source-status planning on an existing Boolean file-rank map."""
from itertools import combinations

def profile(g,kind):
    if g==0:
        return [],1
    if kind=="uniform":
        return [1]*g,2
    nums=[g+2*j+1 for j in range(g)]
    return (nums if kind=="forward" else list(reversed(nums))),4*g

def weights(nums,d):
    values=[1]
    for v in nums:
        values=[a*(d-v) for a in values]+[a*v for a in values]
    return values

def totals(nums,d):
    n=1<<len(nums)
    out=[d**len(nums)]+[0]*(n-1)
    for mask in range(1,n):
        low=mask&-mask
        out[mask]=out[mask^low]//d*nums[low.bit_length()-1]
    return out

def sparse(truth,nums,d):
    n=1<<len(nums)
    w=weights(nums,d)
    overall=totals(nums,d)
    use_no=truth.bit_count()>n//2
    support=((1<<n)-1)^truth if use_no else truth
    yes=[0]*n
    while support:
        low=support&-support
        world=low.bit_length()-1
        support-=low
        sub=world
        while True:
            yes[sub]+=w[world]
            if not sub:
                break
            sub=(sub-1)&world
    if use_no:
        yes=[a-b for a,b in zip(overall,yes)]
    return yes,overall

def zeta(truth,nums,d):
    n=1<<len(nums)
    yes=weights(nums,d)
    for i in range(n):
        if not (truth>>i)&1:
            yes[i]=0
    for bit in range(len(nums)):
        step=1<<bit
        for start in range(0,n,2*step):
            for j in range(start,start+step):
                yes[j]+=yes[j+step]
    return yes,totals(nums,d)

def subset_guaranteed(truth,g,pins,target):
    # Used where some legal worlds are assigned zero mass.
    return all((truth>>w)&1==target for w in range(1<<g) if w&pins==pins)

def thresholds(truth,g,yes,all_mass,interior):
    n=1<<g
    target=(truth>>(n-1))&1
    best95=proof=None
    for mask in sorted(range(n),key=lambda m:(m.bit_count(),m)):
        agree=yes[mask] if target else all_mass[mask]-yes[mask]
        if best95 is None and all_mass[mask] and 20*agree>=19*all_mass[mask]:
            best95=mask
        certain=(agree==all_mass[mask]) if interior else subset_guaranteed(truth,g,mask,target)
        if proof is None and certain:
            proof=mask
        if best95 is not None and proof is not None:
            break
    return [best95,proof]

def leaf(yes,total,legal_yes,legal):
    return min(yes,total-yes), total if total and legal_yes in (0,legal) else 0

def cells(table,b,c):
    both=table[b|c]
    # First index is the status of b; then c toggles within the pair.
    return table[0]-table[b]-table[c]+both,table[c]-both,table[b]-both,both

def solve(truth,nums,d,marginals):
    yes,all_mass=marginals
    g=len(nums)
    total=all_mass[0]
    interior=all(0<x<d for x in nums)
    legal_yes,legal=(yes,all_mass) if interior else zeta(truth,[1]*g,2)
    status=thresholds(truth,g,yes,all_mass,interior)
    single=[]
    for j in range(g):
        b=1<<j
        inactive=leaf(yes[0]-yes[b],total-all_mass[b],legal_yes[0]-legal_yes[b],legal[0]-legal[b])
        active=leaf(yes[b],all_mass[b],legal_yes[b],legal[b])
        single.append((inactive[0]+active[0],j,inactive[1]+active[1]))
    none=leaf(yes[0],total,legal_yes[0],legal[0])
    if g<2:
        best=single[0] if single else (none[0],None,none[1])
        return dict(total=total,yes=yes[0],pins=status,budget=min(2,g),none=none,
                    one=best,plans={})
    # Store optimal second tests for both branches of every possible first test.
    by_first=[([],[]) for _ in nums]
    fixed=[]
    pair_details={}
    for i,j in combinations(range(g),2):
        y=cells(yes,1<<i,1<<j)
        a=cells(all_mass,1<<i,1<<j)
        if interior:
            leaves=[leaf(v,t,v,t) for v,t in zip(y,a)]
        else:
            leaves=[leaf(*row) for row in zip(y,a,cells(legal_yes,1<<i,1<<j),cells(legal,1<<i,1<<j))]
        def two(u,v):
            return leaves[u][0]+leaves[v][0],leaves[u][1]+leaves[v][1]
        for first,second,indices in ((i,j,((0,1),(2,3))),(j,i,((0,2),(1,3)))):
            for status_index,(u,v) in enumerate(indices):
                risk,cert=two(u,v)
                by_first[first][status_index].append((risk,second,cert))
        risk=sum(v[0] for v in leaves)
        cert=sum(v[1] for v in leaves)
        fixed.append((risk,i,j,cert))
        pair_details[i,j]=(risk,cert)
    def plan_pair(first,second):
        risk,cert=pair_details[tuple(sorted((first,second)))]
        return [risk,cert,first,second,second]
    adaptive=[]
    for first,(left,right) in enumerate(by_first):
        l,r=min(left),min(right)
        adaptive.append((l[0]+r[0],first,l[1],r[1],l[2]+r[2]))
    def encode(row):
        risk,first,left,right,cert=row
        return [risk,cert,first,left,right]
    best_fixed=min(fixed)
    best_one=min(single)
    plans=dict(fixed=plan_pair(best_fixed[1],best_fixed[2]),recent=plan_pair(g-1,g-2),
               greedy=encode(adaptive[best_one[1]]),adaptive=encode(min(adaptive)))
    return dict(total=total,yes=yes[0],pins=status,budget=2,none=none,one=best_one,plans=plans)
