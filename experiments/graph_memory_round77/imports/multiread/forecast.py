"""Emit one extra address from a bounded stack of earlier, edited-safe source modules."""
from collections import Counter, defaultdict
from math import lcm
from external import HERE, OLD, selected
from shared import EXP, PANEL, read, roster, save, sig, task

LIMITS = (1, 2, 4, None)
START = (frozenset(),frozenset(),None,((),(),(),()),())


def choose(order, seen, fixtures):
    scanned, visited = 0, 0
    fallback_anchor = fallback = None
    for anchor in order:
        records = fixtures[anchor]["candidates"]
        scanned += 1
        visited += len(records)
        eligible = [r for r in records if r[0] not in seen]
        if not eligible:
            continue
        name = max(eligible,key=lambda r:r[1])[0]
        if fallback is None:
            fallback_anchor, fallback = anchor, name
        explicit = [r for r in eligible if r[2] is not None]
        if explicit:
            best = min(explicit,key=lambda r:r[3])[0]
            return anchor,best,name,scanned,visited
    return fallback_anchor,fallback,fallback,scanned,visited


def update(state, search, feedback, aliases, python_files, fixtures, cost):
    seen, edited, original, levels, hot = state
    if search:
        paths = tuple(aliases[p-1] for p in search)
        seen = seen.union(paths)
        hot = (*hot,paths)[-8:]
    if feedback:
        kind,i = feedback
        p = aliases[i-1]
        hot = (*hot,(p,))[-8:]
        seen = seen.union([p])
        if kind == "edit":
            edited = edited.union([p])
            if original == p:
                original = None
            levels = tuple(tuple(a for a in order if a!=p) for order in levels)
        else:
            assert kind == "read"
            valid = p in python_files and p in fixtures and p not in edited
            original = p if valid else None
            if valid:
                if p not in levels[2]:
                    cost["new_four_slot_sources"] += 1
                    cost["source_bytes_at_cache_miss"] += fixtures[p]["n_bytes"]
                    cost["sibling_rows_at_cache_miss"] += len(fixtures[p]["candidates"])
                cost["eligible_read_events"] += 1
                levels = tuple(((p,)+tuple(a for a in order if a!=p))[:limit]
                               for limit,order in zip(LIMITS,levels))
    return seen,edited,original,levels,hot


def decay_and_vote(hot):
    unit=lcm(*(len(event) for event in hot))
    scores,decay=Counter(),Counter()
    recent={}
    for i,paths in enumerate(hot):
        weight=unit//len(paths)
        for pos,p in enumerate(paths):
            scores[p]+=weight
            decay[p]+=weight*(1<<i)
            recent[p]=(i,-pos)
    vote=sorted(scores,key=lambda p:(scores[p],recent[p]),reverse=True)
    order=sorted(vote,key=decay.__getitem__,reverse=True)
    return order[:3],vote[:3]


def heldout():
    keep={v["id"] for v in selected()}
    return [s for s in read(OLD/"trees.json.gz") if s["id"] in keep],read(OLD/"feedback.json.gz")


def run():
    keep={f:{v["id"] for v in rows} for f,rows in roster().items()}
    sources,actions=[read(PANEL/(f+".json.gz")) for f in ("sources","actions")]
    for f in sources:
        sources[f]=[s for s in sources[f] if s["id"] in keep[f]]
    sources["independent"],actions["independent"]=heldout()
    aliases=read(HERE.parent/"aliases.json.gz")
    aliases["independent"]=read(HERE/"external-aliases.json.gz")
    graphs=read(HERE.parent/"neighbours.json.gz")
    graphs.update(read(HERE/"external-neighbours.json.gz"))
    packets={}
    costs={}
    oldpred=read(PANEL/"predictions.json.gz")
    alt=read(EXP/"graph_memory_round73/robust_read/predictions.json.gz")["moatless"]
    oldpred["independent"]=alt
    parent_predictions=read(HERE.parent/"predictions.json.gz")
    for f,srcs in sources.items():
        prior={(r["id"],r["section"],r["node"]):r["orders"]["read"] for r in oldpred[f]}
        original={(r[0],r[1],r[2]):r[-1][3] for r in parent_predictions.get(f,[])}
        rows=[]
        total=Counter()
        for src in srcs:
            q=src["id"]
            t=task(q)
            meta=aliases[f][t]
            assert meta["trace_status"]=="ok"
            ids=meta["alias"]
            allowed=set(meta["python_reads"])
            graph=graphs[t]
            ys=actions[f][q]
            audit_pool={a:({v[0] for v in blob["candidates"]},{v[0] for v in blob["candidates"] if v[2] is not None})
                        for a,blob in graph.items()}
            def emit(j,i,state):
                seen,_,a,levels,hot=state
                base,vote=decay_and_vote(hot)
                ref=prior[q,j,i]
                if "decay" in ref:
                    assert base==[ids[x-1] for x in ref["decay"]]
                assert vote==[ids[x-1] for x in ref["full_vote"]]
                single=(a,) if a else ()
                so,po,_,_,_=choose(single,seen,graph)
                s1,p1,_,_,_=choose(levels[0],seen,graph)
                s4,p4,pname,k4,rows4=choose(levels[2],seen,graph)
                if f in parent_predictions:
                    assert po==original[t,j,i]
                # The full union is diagnostic only. It never feeds the choice function.
                oracle=[]
                for order in (single,*levels):
                    union=set().union(*(audit_pool[v][0] for v in order)) - seen
                    explicit=set().union(*(audit_pool[v][1] for v in order)) - seen
                    oracle.append([sorted(union),sorted(explicit)])
                rows.append([t,j,i,base,[po,p1,p4,pname],[so,s1,s4],k4,rows4,len(seen),oracle])
            def advance(state,fs,y):
                return update(state,fs,y,ids,allowed,graph,total)
            if f!="codestory":
                kids=defaultdict(list)
                for n in src["nodes"]:
                    kids[n["parent"]].append(n)
                def walk(parent,state):
                    for n in kids[parent]:
                        i=n["id"]
                        emit(0,i,state)
                        walk(i,advance(state,n["fs"],ys.get(str(i))))
                walk(None,START)
            else:
                fb={(j,i):(k,p) for j,i,k,p in ys}
                for j,sec in enumerate(src["sections"]):
                    if not sec["align"]:
                        continue
                    nodes={n["id"]:n for n in sec["nodes"]}
                    st=START
                    for pos,i in enumerate(sec["first"]):
                        n=nodes[i]
                        assert n["fully_observed"]
                        if pos:
                            assert n["parent"]==sec["first"][pos-1]
                            emit(j,i,st)
                        st=advance(st,n["fs"],fb.get((j,i)))
        assert len(rows)==len({tuple(r[:3]) for r in rows})
        packets[f]=rows
        costs[f]=dict(total)
    save(HERE/"forecasts.json.gz",packets)
    save(HERE/"write-costs.json",costs)
    local=("PROTOCOL_RU.md","external.py","forecast.py","external-aliases.json.gz","external-access.json",
           "external-neighbours.json.gz","write-costs.json","forecasts.json.gz")
    parent=("shared.py","imports.py","collect.py","aliases.json.gz","neighbours.json.gz","predictions.json.gz","seal.json")
    ext=("trees.json.gz","feedback.json.gz","roster.json.gz")
    save(HERE/"seal.json",dict(local={s:sig(HERE/s) for s in local},parent={s:sig(HERE.parent/s) for s in parent},
                               independent={s:sig(OLD/s) for s in ext}))
    print({f:len(rows) for f,rows in packets.items()})


if __name__=="__main__":
    run()
