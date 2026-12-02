"""Walk forward over native links, compare every rank and confirmed next-action grade."""
import math
from collections import defaultdict,Counter
from cohort import HERE,RELEASES,choose,read,save,sha
from extract import extract


def order(rows):
    scale=math.lcm(*(len(s) for s in rows))
    counts=Counter()
    tie={}
    for s in rows:
        for i,k in enumerate(s):
            counts[k]+=scale//len(s)
            tie[k]=min(tie.get(k,i),i)
    return sorted(counts,key=lambda k:(-counts[k],tie[k],k))


def synthetic():
    def node(i,par,name,inp,obs):
        return dict(node_id=i,parent_id=par,action={"action_args_class":name+"Args",**inp},observation=obs)
    root=dict(node_id=0,parent_id=None)
    search=node(1,0,"GrepTool",{},dict(properties=dict(matches=[{"file_path":"x.py"},{"file_path":"x.py"},{"file_path":"y.py"}])))
    lookup=node(2,1,"ReadFile",{"file_path":"x.py"},dict(artifact_changes=[{"artifact_type":"file","artifact_id":"x.py","change_type":"added"}]))
    error=node(3,1,"StringReplace",{"path":"y.py"},dict(expect_correction=True,properties=dict(diff="sample")))
    ambiguous=dict(node_id=4,parent_id=1,action_steps=[{"action":lookup["action"],"observation":lookup["observation"]}]*2)
    leak=node(5,2,"Glob",{},dict(message="z.py",properties={"unused":{"file_path":"leak.py"}}))
    none=node(6,5,"ReadFile",{"file_path":"unconfirmed.py"},dict(message="No content"))
    ns,labels,stat=extract(dict(nodes=[root,search,lookup,error,ambiguous,leak,none]))
    assert len(labels)==1 and 2 in labels and len(ns[1]["fs"])==2 and labels[2][1]==ns[1]["fs"][0]
    assert not ns[5]["fs"] and stat["multiple_action_nodes"]==1 and stat["failed_read_edit"]==1 and stat["no_confirmation"]==1
    assert order([])==[] and order([[2,1],[3,2]])==[2,3,1]


def main():
    synthetic()
    ledger=read(HERE/"source-ledger.json.gz")
    roster=read(HERE/"cohort.json")["roster"]
    assert choose(ledger)==roster
    assert len(set(r["id"] for r in roster))==len(roster)
    pred={(r["id"],r["node"]):r for r in read(HERE/"prefix-predictions.json.gz")}
    grading={(r["id"],r["node"]):r for r in read(HERE/"per-action.json.gz")}
    labels=read(HERE/"closed-labels.json.gz")
    results=read(HERE/"results.json")
    audit=Counter()
    agg=defaultdict(Counter)
    for row in read(HERE/"projection.json.gz"):
        rec={z["id"]:z for z in row["nodes"]}
        out=defaultdict(list)
        for i,n in rec.items():
            out[n["parent"]].append(i)
        root,=out[None]
        work=[(root,(),())]
        completed=set()
        accum=agg[row["release"]]
        accum["branching_records"]+=any(len(outs)>1 for par,outs in out.items() if par is not None)
        while work:
            i,src,rows=work.pop()
            assert i not in completed
            completed.add(i)
            r=rec[i]
            key=row["id"],i
            if r["parent"] is not None:
                saved=pred[key]
                assert saved["sources"]==list(src) and saved["all"]==order(rows) and saved["recent"]==(list(rows[-1]) if rows else [])
                audit["prefix_pairs"]+=1
                entry=labels[row["id"]].get(str(i))
                if entry:
                    y=entry[1]
                    for m,vs in (("all",order(rows)),("recent",rows[-1] if rows else [])):
                        expected=next((k for k,f in enumerate(vs,1) if f==y),0)
                        assert grading[key][m]==expected
                        for depth in (1,3):
                            accum[m+str(depth)]+=int(0<expected<=depth)
                    audit["actions"]+=1
            if r["fs"] and tuple(r["fs"]) not in rows:
                src=(*src,i)
                rows=(*rows,tuple(r["fs"]))
            work.extend((n,src,rows) for n in out[i])
        assert len(completed)==len(row["nodes"])
    for rel,stats in agg.items():
        assert stats["branching_records"]==results[rel]["branching_records"]
        for m in ("all","recent"):
            for k in (1,3):
                assert results[rel]["metrics"][m]["hit"+str(k)]==stats[m+str(k)]
    save(HERE/"verification.json",dict(**audit,synthetic="ok",cohort_recomputed=True,source_sha256=sha((HERE/"projection.json.gz").read_bytes()),
                                      result_sha256=sha((HERE/"results.json").read_bytes())))
    print(audit)


if __name__=="__main__":
    main()
