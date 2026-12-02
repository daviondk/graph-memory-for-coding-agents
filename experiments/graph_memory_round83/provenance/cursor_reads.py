"""Prospective transfer of the frozen archive router to native Cursor Read targets."""
import argparse
from hashlib import sha256
import routing as rt

PANELS=("CursorRead1","CursorRead2")


def sessions(panel):
    folder=rt.HERE.parent/"behavior"
    seal=rt.read(folder/"seal.json")["files"]
    def load(name):
        p=folder/name
        rt.require(sha256(p.read_bytes()).hexdigest()==seal[name],name)
        return rt.read(p)
    inputs,targets,roster=map(load,("inputs.json.gz","targets.json.gz","roster.json.gz"))
    for sid,blocks in sorted(inputs.items()):
        r=roster[sid]
        if r["run"]!=panel[-1] or rt.training_project(r["project"]):
            continue
        records,slots=[],()
        labels=dict(targets[sid])
        for cut,starts,receipts in blocks:
            if records:
                for start in starts:
                    if labels[start]:
                        records[-1].queries.append((start,labels[start]))
            for end,start,value in sorted(receipts):
                if start:
                    continue
                rt.require(end>=cut and isinstance(value,list),"search receipt")
                paths=tuple(value)
                bits=sum((v in paths)<<i for i,v in enumerate(slots))
                records.append(rt.Source(paths,slots,bits,[]))
                slots=tuple(dict.fromkeys(paths+slots))[:3]
        yield sid,r["task"],r["project"],records


def predictions():
    model=rt.read(rt.HERE/"router.json")
    out={}
    for panel in PANELS:
        for sid,task,project,records in sessions(panel):
            rt.require(project not in model["train"]["projects"],"native transfer disjoint projects")
            rows=[]
            for rec in records:
                calls=[]
                for t,q in rec.queries:
                    slot=rt.position(rec.slots,q)
                    decisions=[rt.decide(model["routers"][p],rec.signature,slot,len(rec.paths))
                               for p in sorted(model["routers"])]
                    calls.append([t,slot,decisions])
                rows.append(dict(width=len(rec.paths),calls=calls))
            out[panel+"/"+sid]=dict(task=task,project=project,sources=rows)
    return out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    rt.store("native_forecasts.json.gz",predictions(),cli.parse_args().verify)
