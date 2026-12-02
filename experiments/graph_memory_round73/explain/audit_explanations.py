from collections import Counter, defaultdict
from pathlib import Path
import random
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"bitmap"))
from operators import sort_or_cohort
from panel import policies,prepare,reference,save,windows
from reach import Index,decide
from certificates import assignments,by_size,explain,sources_from_world,world_from_sources


def verify(g,a,W,out):
    expected="already_second" if a in W else "changeable" if W else "unreachable"
    assert out["status"]==expected
    if expected=="unreachable":
        assert out["pins"]==0 and out["nearest"] is None
        return
    if expected=="already_second":
        assert out["nearest"]==a and out["pins"] is None
        return
    nearest,locks=out["nearest"],out["pins"]
    assert nearest in W and (a^nearest).bit_count()==min((a^w).bit_count() for w in W)
    assert all((a^w)&locks for w in W)
    assert all((a^w)&out["greedy"] for w in W)
    # Every smaller lock has a superset at size opt-1. A feasible witness for each
    # such superset proves every smaller choice leaves at least one witness alive.
    for pin in by_size(g,locks.bit_count()-1):
        assert any(not((a^w)&pin) for w in W)


def run(check):
    rng=random.Random(73689)
    cases=Counter()
    for _ in range(256):
        g=rng.randrange(8)
        a=rng.randrange(1<<g)
        bits=rng.getrandbits(1<<g)
        out=explain(g,a,bits)
        verify(g,a,set(assignments(bits)),out)
        cases[out["status"]]+=1
    assert len(cases)==3
    counts=Counter()
    hist={k:Counter() for k in ("nearest","pins","arbitrary","greedy","saved_changes","saved_locks")}
    rows=[]
    tasks=set()
    task_runs=set()
    for w in windows():
        events=w["events"]
        prepared=prepare(events)
        for mode,fixed,groups in policies(w):
            g=len(groups)
            a=(1<<g)-1
            maps=sort_or_cohort(events,fixed,groups,False)
            idx=Index(events,fixed,groups)
            changes=[]
            for p,bits in maps.items():
                out=explain(g,a,bits)
                W=list(assignments(bits))
                verify(g,a,W,out)
                counts[out["status"]]+=1
                if out["status"]!="changeable":
                    continue
                tasks.add(w["task"])
                task_runs.add((w["run"],w["session"]))
                shortest=sources_from_world(out["nearest"],fixed,groups)
                assert reference(prepared,shortest)[1]==p
                witness,_=decide(idx,p,"forced")
                first=world_from_sources(witness,fixed,groups)
                assert first in W
                k=(a^out["nearest"]).bit_count()
                k0=(a^first).bit_count()
                l=out["pins"].bit_count()
                l0=out["greedy"].bit_count()
                for key,val in zip(hist,(k,l,k0,l0,k0-k,l0-l)):
                    hist[key][val]+=1
                changes.append([p,first,out["nearest"],out["pins"],out["greedy"],len(W)])
            rows.append(dict(run=w["run"],session=w["session"],task=w["task"],stop=w["stop"],mode=mode,
                             fixed=fixed,groups=groups,files=changes))
    stats=dict(status=counts,counts=hist,tasks_with_change=len(tasks),sessions_with_change=len(task_runs),
               synthetic=cases,windows=len(rows))
    save(HERE/"summary.json",stats,check)
    save(HERE/"per-file.json.gz",rows,check)
    print(stats)


if __name__=="__main__":
    run("--verify" in sys.argv)
