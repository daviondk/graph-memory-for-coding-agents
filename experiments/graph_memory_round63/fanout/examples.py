"""Show largest realized changes in recall for the primary holdout contrast."""
from fractions import Fraction
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def select():
    raw=read(HERE/"fresh-rows.json.gz")["repositories"]
    streams=read(HERE.parent/"panel/events.json.gz")
    candidates=[]
    for repo,obj in sorted(raw.items()):
        for row in obj["raw_queries"]["B"]:
            old,new=(r[0] for r in row["graded"][:2])
            delta=Fraction(new-old,len(row["targets"]))
            candidates.append((delta,repo,row["step"],row))
    result={}
    for name,value in (("loss",min(x[0] for x in candidates)),("gain",max(x[0] for x in candidates))):
        delta,repo,step,row=next(x for x in candidates if x[0]==value)
        paths=raw[repo]["paths"]
        known=set(row["visible"])
        left,right=(set(o) for o in row["ranks"][:2])
        changes={}
        for i in sorted(left^right):
            supports=[t for t in row["history"] if paths[i] in streams[repo][t][1]]
            sizes=[len(streams[repo][t][1]) for t in supports]
            changes[paths[i]]=dict(direction="added" if i in right else "removed",
                gold=i in known,historical_event_sizes=sizes,count_score=len(sizes),
                size_score=str(sum((Fraction(1,m-1) for m in sizes),Fraction())))
        result[name]=dict(repo=repo,step=step,commit=row["sha"],anchor=row["anchor"],
                          recall_delta=str(delta),targets=row["targets"],changes=changes)
    return result


if __name__=="__main__":
    result=select()
    p=HERE/"fresh-examples.json"
    if "--verify" in sys.argv:
        assert json.loads(p.read_bytes())==result
    else:
        p.write_bytes((json.dumps(result,sort_keys=True,indent=2)+"\n").encode())
    for direction,v in result.items():
        print(direction,v["repo"],v["step"],v["recall_delta"])
