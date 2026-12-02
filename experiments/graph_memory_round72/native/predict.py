"""Produce prefix ranks for every nonroot node, before reading any next-action file labels."""
from fractions import Fraction
from collections import Counter,defaultdict
from cohort import HERE,read,save,sha


def inspect(ns):
    nodes={n["id"]:n for n in ns}
    roots=[i for i in nodes if nodes[i]["parent"] is None]
    children=defaultdict(list)
    for i,r in nodes.items():
        children[r["parent"]].append(i)
    good={}
    invalid=Counter()
    for i,r in nodes.items():
        cur=i
        chain=[]
        while cur is not None and cur in nodes and cur not in chain:
            chain.append(cur)
            cur=nodes[cur]["parent"]
        if cur is None and len(roots)==1:
            good[i]=chain[::-1]
        else:
            why="multiple_roots" if cur is None else "cycle" if cur in chain else "missing_parent"
            invalid[why]+=1
    return nodes,good,children,roots,invalid


def scores(sources):
    total=Counter()
    best={}
    for fs in sources.values():
        for i,file in enumerate(fs):
            total[file]+=Fraction(1,len(fs))
            best[file]=min(i,best.get(file,i))
    return sorted(total,key=lambda f:(-total[f],best[f],f))


def main():
    predictions=[]
    structs=[]
    for src in read(HERE/"projection.json.gz"):
        nodes,chains,children,roots,invalid=inspect(src["nodes"])
        valid_obs={i:nodes[i]["fs"] for i,parents in chains.items() if nodes[i]["fs"] and not any(nodes[i]["fs"]==nodes[j]["fs"] for j in parents[:-1])}
        full=scores(valid_obs)
        leaves=[]
        for i,ch in chains.items():
            previous={j:valid_obs[j] for j in ch[:-1] if j in valid_obs}
            allprior=scores(previous)
            recent=next(reversed(previous.values()),[]) if previous else []
            if nodes[i]["parent"] is not None:
                predictions.append(dict(id=src["id"],node=i,parent=nodes[i]["parent"],all=allprior,recent=recent,
                                        sources=list(previous)))
            if not children[i]:
                local={j:valid_obs[j] for j in ch if j in valid_obs}
                own=scores(local)
                shared={p for j,fs in valid_obs.items() if j not in local for p in fs}
                leaves.append(dict(node=i,ancestor=list(local),own=own[:3],flat=full[:3],
                                   foreign=[f for f in full[:3] if f not in own],
                                   mixed=[f for f in full[:3] if f in own and f in shared]))
        structs.append(dict(id=src["id"],repo=src["repo"],release=src["release"],nodes=len(nodes),
                            rooted=len(chains),roots=roots,invalid=dict(invalid),edges=len(chains)-int(bool(chains)),
                            branchpoints=[i for i in chains if len(children[i])>1],leaves=leaves,
                            source_nodes=list(valid_obs),total_usable_sources=sum(bool(n["fs"]) for n in nodes.values())))
    save(HERE/"prefix-predictions.json.gz",predictions)
    save(HERE/"structure.json.gz",structs)
    names=["cohort.json","source-ledger.json.gz","PROTOCOL_RU.md","SCHEMA_RU.md","cohort.py","extract.py","predict.py",
           "projection.json.gz","closed-labels.json.gz","extraction-status.json","prefix-predictions.json.gz","structure.json.gz"]
    save(HERE/"prediction-seal.json",{n:sha((HERE/n).read_bytes()) for n in names})


if __name__=="__main__":
    main()
