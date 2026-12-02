"""Choose task IDs using only the pinned base rank, support stability and source count."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
sys.path.insert(0,str(HERE.parent/"slots"))
from io72 import save
from evaluate import windows,prepare,reference


def main():
    strata=defaultdict(list)
    totals=defaultdict(Counter)
    for w in windows():
        events=w["events"]
        fixed=w["blocks"][-1]
        free=len(events)-fixed.bit_count()
        k="2-4" if 2<=free<=4 else "5-8" if 5<=free<=8 else "9-15" if 9<=free<=15 else None
        if not k:
            continue
        label=w["run"]+"/"+k
        totals[label]["roster_windows"]+=1
        p=reference(prepare(events),fixed)[0]
        if any(p in ids for j,(_,ids) in enumerate(events) if not fixed>>j&1):
            continue
        totals[label]["eligible"]+=1
        key=sha256(("R72-smt|"+w["run"]+"|"+w["session"]+"|"+str(w["stop"])).encode()).hexdigest()
        strata[label].append(dict(key=key,run=w["run"],session=w["session"],stop=w["stop"],task=w["task"],
                                  fixed=fixed,events=events,p=p,free=free,cell=label))
    selected=[]
    for run in "234":
        for k in ("2-4","5-8","9-15"):
            cell=run+"/"+k
            used=set()
            for row in sorted(strata[cell],key=lambda r:r["key"]):
                if row["session"] in used:
                    continue
                used.add(row["session"])
                selected.append(row)
                if len(used)==5:
                    break
            totals[cell]["selected"]=len(used)
    save(HERE/"roster.json.gz",selected)
    save(HERE/"selection.json",dict(cells=totals,windows=len(selected),sessions=len({(r["run"],r["session"]) for r in selected}),
        tasks=len({r["task"] for r in selected}),roster_sha256=sha256((HERE/"roster.json.gz").read_bytes()).hexdigest()))
    print({k:v["selected"] for k,v in totals.items()},len(selected))


if __name__=="__main__":
    main()
