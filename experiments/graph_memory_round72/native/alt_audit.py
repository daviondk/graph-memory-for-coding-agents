"""Independent forward audit of every actionable ancestor, receipt and leaf in the public projections."""
from collections import Counter,defaultdict
from alt_extract import shape,observations,sweexp
from audit import order
from cohort import HERE,KNOWN,read,save,sha


def synthetic():
    tree,first=shape(["MCTS Tree","└── [1] Node ()","    ├── [2] Node (search_files)","    │   └── [2] Node (read_file)","    └── [2] Node (execute_command)"])
    assert [n["parent"] for n in tree]==[None,0,1,0] and first==[0,1,2]
    base=dict(action='{ directory_path: "/tmp/tmpxyz", path: "x.py" }',ok=True,name="search_files",receipt="")
    data="Here's the result of running the search query\nFound 1 result\n\nx.py\n│----\n│x_fake.py\n│----"
    assert observations(dict(base,message=data),None)==("/tmp/tmpxyz",["x.py"],None)
    base.update(name="read_file")
    msg="Here's the full content of the file:\n<fs_file_path>x.py</fs_file_path>"
    assert observations(dict(base,message=msg),None)[2]==("read","x.py")
    assert observations(dict(base,message=msg,ok=False),None)[2] is None
    assert observations(dict(base,message=msg.replace(">x.py",">other.py")),None)[2] is None
    assert sweexp(b'[{"node_id":10},{"node_id":2}]')[1]["explicit_parent_entries"]==0


def main():
    synthetic()
    selected=read(HERE/"alt-cohort.json")["roster"]
    assert len({r["id"] for r in selected})==len(selected)
    assert not {r["id"] for r in selected}&(KNOWN|{r["id"] for r in read(HERE/"cohort.json")["roster"]})
    pred={(z["id"],z["section"],z["node"]):z for z in read(HERE/"alt-predictions.json.gz")}
    actions={(z["id"],z["section"],z["node"]):z for z in read(HERE/"alt-per-action.json.gz")}
    closed={(key,j,i):(kind,y) for key,rs in read(HERE/"alt-closed-labels.json.gz").items() for j,i,kind,y in rs}
    report=read(HERE/"alt-results.json")
    local=Counter()
    for doc in read(HERE/"alt-projection.json.gz"):
        counts=Counter()
        for j,sect in enumerate(doc["sections"]):
            children=defaultdict(list)
            for n in sect["nodes"]:
                children[n["parent"]].append(n)
            root,=children[None]
            work=[(root,(),())]
            while work:
                n,sources,rows=work.pop()
                k=(doc["id"],j,n["id"])
                oracle=order(rows)
                if n["parent"] is not None and n["fully_observed"]:
                    assert pred[k]["sources"]==list(sources) and pred[k]["all"]==oracle
                    recent=list(rows[-1]) if rows else []
                    assert pred[k]["recent"]==recent
                    if k in closed:
                        kind,gold=closed[k]
                        for model,ls in (("all",oracle),("recent",recent)):
                            rank=next((v for v,file in enumerate(ls,1) if file==gold),0)
                            assert actions[k][model]==rank and actions[k]["kind"]==kind
                            counts[model+"3"]+=0<rank<=3
                        local["compared_actions"]+=1
                    local["compared_prefixes"]+=1
                paths=tuple(n["fs"])
                if paths and paths not in rows:
                    rows=(*rows,paths)
                    sources=(*sources,n["id"])
                if not children[n["id"]]:
                    local["checked_leaves"]+=1
                work.extend((c,sources,rows) for c in children[n["id"]])
        local.update({doc["release"]+"/"+m:c for m,c in counts.items()})
    assert len(closed)==len(actions)==local["compared_actions"] and len(pred)==local["compared_prefixes"]
    for rel,v in report.items():
        for m in ("all","recent"):
            assert v["all_actions"]["ranks"][m]["hit3"]==local[rel+"/"+m+"3"]
    save(HERE/"alt-verification.json",dict(synthetic=True,disjoint_roster=True,counts=local,
        results_sha256=sha((HERE/"alt-results.json").read_bytes())))
    print(local)


if __name__=="__main__":
    main()
