"""Frozen retrieval panel and a separate, controlled degree × path-length stress panel."""
from collections import defaultdict
from stores import prior


def real():
    cases=prior.inputs()
    histories=prior.service.past.archived_history()
    histories.update(prior.service.read(prior.service.R63/"dense_transfer"/"extra-history.json.gz"))
    sources={base:histories.get(base,{}).get("history",[]) for base in cases}
    for base,groups in cases.items():
        assert sources[base] or all(not a for rows in groups.values() for _,a,_,_ in rows)
    return cases,sources


def token(name,length):
    if length=="short":
        return "src/unit/"+name+".py"
    prefix="src/"+("shared_source_segment/"*30)
    need=512-len(name)-3
    return prefix[:need]+name+".py"


def stress():
    cases={}
    histories={}
    for length in ("short","long"):
        groups=defaultdict(list)
        chronological=[]
        for degree in (3,152):
            anchors=[token(f"a{degree}_{i}",length) for i in range(4)]
            partners={a:[token(f"p{degree}_{j}_{i:03d}",length) for i in range(degree)]
                      for j,a in enumerate(anchors)}
            for a in anchors:
                for k in range(8):
                    ps=partners[a] if degree==3 else partners[a][k*19:(k+1)*19]
                    event=[a]+ps
                    chronological.append([str(len(chronological)),len(event),event])
            for an in (1,4):
                for positive in (0,4):
                    used=anchors[:an]
                    selected=[]
                    if positive:
                        # Distribute supported partners across the requested anchors where possible.
                        for i in range(min(positive,an*degree)):
                            selected.append(partners[used[i%an]][i//an])
                    c=selected+[token(f"unseen_{i:03d}",length) for i in range(20-len(selected))]
                    e={p:8 if degree==3 else 1 for p in selected}
                    cell=f"{length}-d{degree}-a{an}-hits{len(selected)}"
                    groups[cell,True].append((cell,used,c,e))
        assert len(chronological)==64
        cases[length]=groups
        histories[length]=chronological[::-1]
    return cases,histories
