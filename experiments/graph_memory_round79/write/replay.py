"""Evaluate bounded path admission policies on the pre-registered R78 read branches."""
import argparse
from collections import Counter, defaultdict, deque
import gzip
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
OBS = EXP / "graph_memory_round78/incremental/observed"
sys.path.insert(0, str(OBS))
import project as prior

PLANS = ("SEARCH-LRU", "READ-LRU", "DIRECT-LRU", "MIX-LRU", "MIX-FIFO", "SLRU", "DIRECT-PROTECT")
SIZES = (3, 8, 16)
SEED = 790801


def panel():
    reference, excluded = prior.panel()
    assert not excluded
    recorded = prior.read(OBS / "projection.json.gz")
    assert {(r["family"],r["uid"]): {k:v for k,v in r.items() if k not in ("family","uid")}
            for r in recorded} == reference
    raw = prior.read(prior.OLD / "sources.json.gz")
    actions = prior.read(prior.OLD / "actions.json.gz")
    raw["independent"] = prior.read(prior.TRANSFER / "trees.json.gz")
    actions["independent"] = prior.read(prior.TRANSFER / "feedback.json.gz")
    out = {}
    for family, tasks in raw.items():
        for task in tasks:
            name = task["id"]
            uid = prior.task_id(name)
            match = reference.get((family,uid))
            if match is None:
                continue
            if family == "codestory":
                chosen = task["sections"][match["section"]]
                events = {n["id"]:n for n in chosen["nodes"]}
                feedback = {i:(label,p) for j,i,label,p in actions[family][name] if j == match["section"]}
            else:
                events = {n["id"]:n for n in task["nodes"]}
                feedback = {int(i):pair for i,pair in actions[family][name].items()}
            trace, searches = [], 0
            for i in match["nodes"]:
                action = feedback.get(i)
                if action:
                    label,p = action
                    assert label in ("read","edit")
                    trace.append(["r" if label=="read" else "e",p])
                row = events[i]["fs"]
                if row:
                    if searches == 10:
                        break
                    searches += 1
                    trace.append(["w",row])
            assert [v for v in trace if v[0]!="e"] == match["ops"]
            assert sum(v[0]=="e" for v in trace) == match["counts"]["confirmed_edits"]
            assert (family,uid) not in out
            out[family,uid] = trace
    assert out.keys() == reference.keys()
    return out


def flatten(ops):
    for kind, body in ops:
        if kind == "w":
            for value in reversed(body):
                yield kind, value
        else:
            yield kind, body


class Memory:
    """Oldest first within each ordered segment. Only the two lists contain identifiers."""

    def __init__(self, plan, limit):
        self.plan = plan
        self.limit = limit
        self.cold, self.hot = [], []
        self.cost = Counter()

    def resident(self, p):
        return p in self.cold or p in self.hot

    def write(self, kind, p):
        allowed = {"SEARCH-LRU":"w","READ-LRU":"r","DIRECT-LRU":"re"}.get(self.plan,"wre")
        if kind not in allowed:
            return
        c, h = self.cold, self.hot
        present = self.resident(p)
        self.cost["writes"] += 1
        self.cost["resident_writes" if present else "inserts"] += 1
        if self.plan in ("DIRECT-PROTECT","SLRU"):
            if self.plan == "DIRECT-PROTECT" and kind == "w" and p in h:
                pass
            else:
                if p in h:
                    h.remove(p)
                elif p in c:
                    c.remove(p)
                protected = (present if self.plan == "SLRU" else kind in ("r","e"))
                if protected:
                    h.append(p)
                else:
                    c.append(p)
                if len(h) > self.limit//2:
                    c.append(h.pop(0))
        elif self.plan == "MIX-FIFO" and present:
            pass
        else:
            if present:
                c.remove(p)
            c.append(p)
        if len(c)+len(h)>self.limit:
            c.pop(0)
            self.cost["evictions"] += 1
        self.cost["peak"] = max(self.cost["peak"], len(c)+len(h))
        assert len(set(c+h)) == len(c)+len(h) <= self.limit


def play(steps, policy, cap):
    memory = Memory(policy, cap)
    hits = []
    for kind,p in steps:
        if kind == "r":
            hits.append(int(memory.resident(p)))
        memory.write(kind,p)
    assert memory.cost["writes"] == memory.cost["resident_writes"]+memory.cost["inserts"]
    assert memory.cost["inserts"]-memory.cost["evictions"] == len(memory.hot)+len(memory.cold)
    return hits, dict(memory.cost)


def intervals(steps):
    last, spans, why, flags = {}, [], [], defaultdict(set)
    for i,(kind,p) in enumerate(steps):
        if kind == "r":
            why.append("".join(sorted(flags[p])) or "new")
            if p in last:
                spans.append((last[p],i,len(why)-1))
        flags[p].add(kind)
        last[p] = i
    return spans,why


def oracle(spans,n,limit):
    # For equal rewards, among intervals simultaneously competing for K slots,
    # dropping the latest finishing one leaves at least as much future capacity.
    live, chosen = [], set()
    for start,end,idx in sorted(spans):
        live = [(b,j) for b,j in live if b > start]
        live.append((end,idx))
        chosen.add(idx)
        if len(live)>limit:
            item = max(live)
            live.remove(item)
            chosen.remove(item[1])
    return [int(i in chosen) for i in range(n)]


def flow_value(spans, length, limit):
    """Independent integral min-cost-flow objective on the time line."""
    adj = [[] for _ in range(length+1)]

    def edge(a,b,cap,cost):
        adj[a].append([b,len(adj[b]),cap,cost])
        adj[b].append([a,len(adj[a])-1,0,-cost])

    for i in range(length):
        edge(i,i+1,limit,0)
    for start,end,_ in spans:
        edge(start,end,1,-1)
    if not length:
        return 0
    total=0
    for _ in range(limit):
        d=[float("inf")]*(length+1)
        prev=[None]*(length+1)
        d[0]=0
        todo=deque([0])
        pending={0}
        while todo:
            a=todo.popleft()
            pending.remove(a)
            for i,(b,reverse,cap,cost) in enumerate(adj[a]):
                if cap and d[a]+cost<d[b]:
                    d[b]=d[a]+cost
                    prev[b]=(a,i)
                    if b not in pending:
                        todo.append(b)
                        pending.add(b)
        if d[-1]>=0:
            break
        total -= int(d[-1])
        b=length
        while b:
            a,i=prev[b]
            item=adj[a][i]
            item[2]-=1
            adj[b][item[1]][2]+=1
            b=a
    return total


def self_test():
    assert play([("w",1),("w",2),("r",1),("r",1)],"MIX-LRU",1)[0] == [0,1]
    assert play([("w",1),("w",2),("r",1),("r",1)],"SEARCH-LRU",1)[0] == [0,0]
    assert play([("r",1),("w",2),("w",3),("w",4),("r",1)],"DIRECT-PROTECT",3)[0]==[0,1]
    assert play([("r",1),("w",2),("w",3),("w",4),("r",1)],"SLRU",3)[0]==[0,0]
    # Enumerate feasible resident sets at each step, including bypass.
    rnd=Random(139)
    for _ in range(80):
        steps=[(rnd.choice("rwe"),rnd.randrange(5)) for _ in range(rnd.randint(4,13))]
        spans,why=intervals(steps)
        for k in (1,2,3):
            values={frozenset():0}
            for kind,p in steps:
                nxt={}
                for cache,v in values.items():
                    val=v+int(kind=="r" and p in cache)
                    pool=cache|{p}
                    options=[cache,pool] if len(pool)<=k else [pool-{j} for j in pool]
                    for s in options:
                        nxt[s]=max(nxt.get(s,-1),val)
                values=nxt
            assert sum(oracle(spans,len(why),k))==flow_value(spans,len(steps),k)==max(values.values())


def totals(rows, cap):
    stats = {}
    for policy in (*PLANS,"OPT"):
        hits = 0
        cost = Counter()
        for row in rows:
            res = row["results"][str(cap)][policy]
            hits += sum(res["hit"])
            for name,val in res.get("cost",{}).items():
                if name=="peak":
                    cost[name]=max(cost[name],val)
                else:
                    cost[name]+=val
        stats[policy]=dict(hits=hits,cost=dict(cost))
    return stats


def contrast(rows,cap,control,repeats=10000):
    pairs=[]
    for row in rows:
        a=row["results"][str(cap)]["DIRECT-PROTECT"]["hit"]
        b=row["results"][str(cap)][control]["hit"]
        pairs.append((len(a),sum(x>y for x,y in zip(a,b,strict=True)),
                      sum(x<y for x,y in zip(a,b,strict=True))))
    n,win,loss=map(sum,zip(*pairs))
    rng = Random(SEED)
    values=[]
    for _ in range(repeats):
        sample=rng.choices(pairs,k=len(pairs))
        t,w,l=map(sum,zip(*sample))
        if t:
            values.append(100*(w-l)/t)
    values.sort()
    return dict(control=control,n=n,wins=win,losses=loss,delta_pp=100*(win-loss)/n,
                intervals_95_pp=[values[int(q*(len(values)-1))] for q in (.025,.975)],
                usable_resamples=len(values),
                task_wins=sum(w>l for _,w,l in pairs),task_losses=sum(w<l for _,w,l in pairs))


def run():
    self_test()
    records=[]
    for (fam,uid),ops in sorted(panel().items()):
        steps=list(flatten(ops))
        spans,why=intervals(steps)
        result={}
        for cap in SIZES:
            policies={}
            for name in PLANS:
                hit,cost=play(steps,name,cap)
                policies[name]=dict(hit=hit,cost=cost)
            upper=oracle(spans,len(why),cap)
            assert sum(upper)==flow_value(spans,len(steps),cap)
            assert all(sum(x["hit"])<=sum(upper) for x in policies.values())
            chosen=[(a,b) for a,b,i in spans if upper[i]]
            for i in range(len(steps)):
                assert sum(a<=i<b for a,b in chosen)<=cap
            policies["OPT"]=dict(hit=upper)
            result[str(cap)]=policies
        records.append(dict(family=fam,uid=uid,ops=ops,read_provenance=why,results=result))
    summary={}
    for fam in sorted({r["family"] for r in records}):
        rows=[r for r in records if r["family"]==fam]
        reasons=Counter(s for r in rows for s in r["read_provenance"])
        summary[fam]=dict(tasks=len(rows),reads=sum(reasons.values()),provenance=dict(reasons),
                          capacities={str(k):totals(rows,k) for k in SIZES},
                          contrast={p:contrast(rows,8,p) for p in ("MIX-LRU","SLRU")})
    assert sum(x["reads"] for x in summary.values())==343
    assert sum(n for x in summary.values() for pattern,n in x["provenance"].items()
               if pattern=="new" or "w" not in pattern)==162
    digests=prior.sources()
    paths=[OBS/"project.py",OBS/"projection.json.gz",HERE/"PROTOCOL_RU.md",Path(__file__)]
    digests.update({p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest() for p in paths})
    return dict(panels=summary,digests=digests,seed=SEED,bootstrap=10000),records


def write_or_check(path, value, verify):
    compact = path.suffix==".gz"
    raw=(json.dumps(value,ensure_ascii=True,sort_keys=True,indent=None if compact else 2,
                    separators=(",",":") if compact else None)+"\n").encode()
    if verify:
        stored=path.read_bytes()
        assert (gzip.decompress(stored) if compact else stored)==raw,path.name
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if compact else raw)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    summary,records=run()
    write_or_check(HERE/"summary.json",summary,args.verify)
    write_or_check(HERE/"trace.json.gz",records,args.verify)
    for f,p in summary["panels"].items():
        print(f,p["reads"],p["provenance"],{k:v["hits"] for k,v in p["capacities"]["8"].items()},p["contrast"])
