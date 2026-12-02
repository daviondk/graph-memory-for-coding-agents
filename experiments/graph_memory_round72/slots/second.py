"""Explicit equal-width source histories for the exact runner-up reduction."""
from collections import Counter
from itertools import combinations
from pathlib import Path
from random import Random
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from io72 import save


def encode(n, edges, threshold):
    incident = [[] for _ in range(n)]
    for i,(u,v) in enumerate(edges):
        twins = [2+2*i,3+2*i]
        incident[u].extend(twins)
        incident[v].extend(twins)
    assert max(map(len,incident))<=6
    searches = [[1,*members] for members in incident]
    required = [[1]]
    for i in range(len(edges)):
        required.extend([[2+2*i,3+2*i] for _ in range(threshold-1)])
    required.extend([[0] for _ in range(threshold)])
    counter = 2+2*len(edges)
    rows = []
    for ids in searches+required:
        rest = 7-len(ids)
        rows.append(ids+list(range(counter,counter+rest)))
        counter += rest
    assert all(len(set(ids))==len(ids)==7 for ids in rows)
    return rows


def sorted_rank(rows,n,chosen):
    scores = Counter()
    tie = {}
    for j, ids in enumerate(rows):
        if j<n and not chosen&(1<<j):
            continue
        for offset,p in enumerate(ids):
            scores[p]+=1
            tie[p]=(-j,offset)
    return sorted(scores,key=lambda p:(-scores[p],tie[p])).index(0)+1


def trial(n,edges,t):
    rows = encode(n,edges,t)
    ranks = set()
    for chosen in range(1<<n):
        rank = sorted_rank(rows,n,chosen)
        induced = sum(bool(chosen&(1<<u)) and bool(chosen&(1<<v)) for u,v in edges)
        assert rank==1+int(chosen.bit_count()>=t)+2*induced
        ranks.add(rank)
    # Independent-set decision checked from the combinations of exactly t vertices.
    graph_edges = {tuple(sorted(e)) for e in edges}
    oracle = any(all(pair not in graph_edges for pair in combinations(vertices,2))
                 for vertices in combinations(range(n),t))
    assert oracle==(2 in ranks)
    return dict(n=n,edges=edges,threshold=t,width=7,rows=len(rows),worlds=1<<n,
                exact_second=oracle,rank_support=sorted(ranks))


def study():
    records = []
    possible = list(combinations(range(4),2))
    for code in range(1<<len(possible)):
        edges = [e for j,e in enumerate(possible) if code&(1<<j)]
        for t in range(1,5):
            records.append(trial(4,edges,t))
    rng = Random(72013)
    for _ in range(48):
        n = rng.randint(5,9)
        pool = list(combinations(range(n),2))
        rng.shuffle(pool)
        degree=Counter()
        edges=[]
        for u,v in pool:
            if degree[u]<3 and degree[v]<3 and rng.random()<.54:
                edges.append((u,v))
                degree[u]+=1
                degree[v]+=1
        records.append(trial(n,edges,rng.randint(1,n)))
    return dict(instances=len(records),positive=sum(r["exact_second"] for r in records),
                worlds=sum(r["worlds"] for r in records),records=records)


if __name__=="__main__":
    result=study()
    save(HERE/"reduction.json.gz",result,"--verify" in sys.argv)
    print({k:v for k,v in result.items() if k!="records"})
