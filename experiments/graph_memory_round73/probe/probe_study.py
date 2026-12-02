"""Count exact live-source reads on every world, with optimal adaptive and fixed controls."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import permutations
import math
import sys
from select_probe import HERE,read,save
sys.path.insert(0,str(HERE.parent/"explain"))
from certificates import variables


def solve(row):
    g=row["g"]
    yes=int(row["truth"],16)
    full=(1<<g)-1
    n=1<<g
    all_worlds,cols=variables(g)
    adaptive_choice={}
    greedy_choice={}
    best_fixed={}
    @lru_cache(None)
    def cube(known,val):
        if not known:
            return all_worlds
        bit=known & -known
        j=bit.bit_length()-1
        return cube(known^bit,val & ~bit) & (cols[j] if val & bit else ~cols[j])

    def impure(c):
        return bool(c & yes and c & ~yes)

    @lru_cache(None)
    def best(known,val):
        c=cube(known,val)
        if not impure(c):
            return 0
        trials=[]
        greedy=[]
        for j in range(g):
            bit=1<<j
            if known & bit:
                continue
            k=known|bit
            trials.append((best(k,val)+best(k,val|bit),j))
            # Children are equally likely and equal sized. Remaining opposite-label
            # pairs after the next test are proportional to sum(positives * negatives).
            left=c & ~cols[j]
            right=c & cols[j]
            lp=(left & yes).bit_count()
            rp=(right & yes).bit_count()
            half=left.bit_count()
            greedy.append((lp*(half-lp)+rp*(half-rp),j))
        cost,j=min(trials)
        adaptive_choice[known,val]=j
        greedy_choice[known,val]=min(greedy)[1]
        return c.bit_count()+cost

    unresolved={}
    for mask in range(full+1):
        val=mask
        count=0
        while True:
            c=cube(mask,val)
            if impure(c):
                count+=c.bit_count()
            if not val:
                break
            val=(val-1)&mask
        unresolved[mask]=count

    @lru_cache(None)
    def fixed(mask):
        if not unresolved[mask]:
            return 0
        cost,j=min((fixed(mask | 1<<j),j) for j in range(g) if not mask & (1<<j))
        best_fixed[mask]=j
        return unresolved[mask]+cost

    adaptive_cost=best(0,0)
    fixed_cost=fixed(0)
    order=[]
    m=0
    while m in best_fixed:
        j=best_fixed[m]
        order.append(j)
        m |= 1<<j
    order += [j for j in range(g) if j not in order]
    def order_cost(seq):
        mask=0
        total=0
        for j in seq:
            total+=unresolved[mask]
            mask|=1<<j
        return total
    if g<=6:
        assert fixed_cost==min(map(order_cost,permutations(range(g))))
    profiles={}
    for method in ("all","oldest","newest","fixed","greedy","adaptive"):
        depth=[]
        binary=[]
        for x in range(n):
            known=val=0
            c=all_worlds
            while impure(c) or method=="all" and known!=full:
                t=known.bit_count()
                if method in ("all","oldest"):
                    j=t
                elif method=="newest":
                    j=g-1-t
                elif method=="fixed":
                    j=order[t]
                elif method=="greedy":
                    j=greedy_choice[known,val]
                else:
                    j=adaptive_choice[known,val]
                assert not known & (1<<j)
                known|=1<<j
                val=known&x
                c &= cols[j] if x & 1<<j else ~cols[j]
            binary.append(bool(c & yes))
            depth.append(known.bit_count())
        assert all(y==bool((yes>>i)&1) for i,y in enumerate(binary))
        profiles[method]=dict(reads=sum(depth),hist=Counter(depth),p95=sorted(depth)[math.ceil(.95*n)-1])
    assert profiles["adaptive"]["reads"]==adaptive_cost<=fixed_cost==profiles["fixed"]["reads"]
    if g<=5:
        @lru_cache(None)
        def explicit(xs):
            labels={(yes>>x)&1 for x in xs}
            if len(labels)==1:
                return 0
            splits=[(tuple(x for x in xs if x & (1<<j)),tuple(x for x in xs if not x & (1<<j))) for j in range(g)]
            return len(xs)+min(explicit(a)+explicit(b) for a,b in splits if a and b)
        assert explicit(tuple(range(n)))==adaptive_cost
    return dict(key=row["key"],n=n,g=g,optimal_fixed_order=order,profiles=profiles,
                adaptive_states=best.cache_info().currsize,nonterminal=len(adaptive_choice))


def execute(verify):
    rows=read(HERE/"roster.json.gz")["rows"]
    reports=[solve(r) for r in rows]
    metrics={}
    for mode in reports[0]["profiles"]:
        values=[r["profiles"][mode]["reads"]/r["n"] for r in reports]
        p95=[r["profiles"][mode]["p95"] for r in reports]
        optimal=[r["profiles"]["adaptive"]["reads"]/r["n"] for r in reports]
        metrics[mode]=dict(mean=sum(values)/len(values),mean_within_query_p95=sum(p95)/len(p95),
                       more_than_optimal=sum(y>x for x,y in zip(optimal,values)),
                       mean_excess=sum(y-x for x,y in zip(optimal,values))/len(values))
    save(HERE/"costs.json.gz",reports,verify)
    stats=dict(metrics=metrics,rows=len(rows),tasks=len({r["task"] for r in rows}),worlds=sum(r["n"] for r in reports),
               fixed_bruteforce=sum(r["g"]<=6 for r in rows),adaptive_bruteforce=sum(r["g"]<=5 for r in rows))
    save(HERE/"summary.json",stats,verify)
    print(stats)


if __name__=="__main__":
    execute("--verify" in sys.argv)
