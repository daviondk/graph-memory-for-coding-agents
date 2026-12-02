"""Separate native diagram structure from first-child detail and cross-section call-ID corroboration."""
from collections import defaultdict,Counter
from cohort import HERE,read,save,sha
from predict import inspect,scores


def agreement(sections):
    evidence=defaultdict(set)
    prefixes={}
    for j,s in enumerate(sections):
        if not s["align"]:
            continue
        nodes={n["id"]:n for n in s["nodes"]}
        prefix=[]
        for i in s["first"][1:]:
            n=nodes[i]
            if not n["tid"]:
                break
            prefix.append(n["tid"])
            evidence[n["tid"]].add((tuple(prefix[:-1]),n["name"],n["fingerprint"]))
            prefixes[j,i]=tuple(prefix)
    bad={t for t,sign in evidence.items() if len(sign)!=1}
    good={k:p for k,p in prefixes.items() if not set(p)&bad}
    successors=defaultdict(set)
    for p in good.values():
        if len(p)>1:
            successors[p[:-1]].add(p[-1])
    forks=[list(p) for p,s in successors.items() if len(s)>1]
    return good,len(bad),forks


def main():
    ranks=[]
    facts=[]
    for src in read(HERE/"alt-projection.json.gz"):
        sections=src["sections"]
        prefix,bad,between=agreement(sections)
        counts=Counter()
        leaves=[]
        for j,s in enumerate(sections):
            raw=s["nodes"]
            if not raw:
                continue
            nodes,paths,children,roots,inval=inspect(raw)
            assert len(paths)==len(nodes) and len(roots)==1 and not inval
            counts["diagrams"]+=1
            counts["aligned_sections"]+=bool(s["align"])
            counts["display_nodes"]+=len(nodes)
            counts["display_edges"]+=len(nodes)-1
            counts["measured_first_child_nodes"]+=sum(n["fully_observed"] for n in nodes.values())
            forks=sum(len(children[n])>1 for n in paths)
            counts["display_forks"]+=forks
            counts["branching_diagrams"]+=bool(forks)
            sources={i:nodes[i]["fs"] for i,ch in paths.items() if nodes[i]["fs"] and not any(nodes[i]["fs"]==nodes[t]["fs"] for t in ch[:-1])}
            counts["unique_search_observations_in_section"]+=len(sources)
            full=scores(sources)[:3]
            for i,ch in paths.items():
                usable={a:sources[a] for a in ch[:-1] if a in sources}
                if len(ch)>1 and nodes[i]["fully_observed"]:
                    ranks.append(dict(id=src["id"],section=j,node=i,all=scores(usable),
                                      recent=next(reversed(usable.values()),[]) if usable else [],
                                      certified_chain=prefix.get((j,i)),sources=list(usable)))
                if not children[i]:
                    local={a:sources[a] for a in ch if a in sources}
                    own=scores(local)
                    leaves.append(dict(section=j,node=i,own=own[:3],flat=full,
                                       exclusive=[f for f in full if f not in own],
                                       monitoring_complete=all(n["fully_observed"] for n in nodes.values())))
        facts.append(dict(id=src["id"],release=src["release"],counts=dict(counts),availability=src["stats"],leaves=leaves,
                          cross_section_forks=between,conflicting_tool_ids=bad,certified_prefix_occurrences=len(prefix),
                          unique_certified_prefixes=len(set(prefix.values()))))
    save(HERE/"alt-predictions.json.gz",ranks)
    save(HERE/"alt-structure.json.gz",facts)
    names=["alt-cohort.json","ALT_SCHEMA_RU.md","ALTERNATIVE_PROTOCOL_RU.md","alt_extract.py","alt_predict.py",
           "alt-projection.json.gz","alt-predictions.json.gz","alt-closed-labels.json.gz","alt-structure.json.gz","alt-extraction-status.json"]
    save(HERE/"alt-seal.json",{n:sha((HERE/n).read_bytes()) for n in names})


if __name__=="__main__":
    main()
