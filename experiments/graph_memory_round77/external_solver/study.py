"""Paired weighted solver benchmark; --verify only reruns the exhaustive reference."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import median
import gc
import gzip
import importlib.util
import json
import platform
import sys
import time

HERE = Path(__file__).resolve().parent
POINT = HERE.parent / "point"
sys.path.insert(0, str(POINT))
spec = importlib.util.spec_from_file_location("point_base", POINT / "study.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
sys.path.insert(0, str(POINT / "sparse"))
from sparse_world import SparseWorld, engine

SEED, CPU, REPEATS, BUDGET = 770523, 15, 6, 10_000_000_000
FIELDS = ["status", "answer", "candidate_status", "candidate", "candidate_ns", "shortcut",
          "proof_calls", "improvements", "reason", "elapsed_ns"]
TIMING = HERE / "timings.json.gz"
SUMMARY = HERE / "summary.json"


def pack(q):
    return None if q is None else list(q)


def fixtures():
    return [
        ("price-and-cardinality-tie", [[(1, ["A"]),(1, ["A"]),(1, ["B"]),(1, ["B"]),
          (2, ["T","B"]),(1, ["T"])], 60, [1,2], "T"], (1,1,1)),
        ("longer-cheaper", [[(5, ["X","Y","U","V","W"]),(1, ["X"]),(1, ["Y"]),
          (1, ["B"]),(1, ["B"]),(1, ["T"])], 56, [1,2,4], "T"], (2,2,6)),
        ("coupled-repeated-files", [[(7, ["X","T"]),(2, ["X","R"]),(1, ["T"]),(3, ["R","X"])],
          8, [5,2], "T"], None),
        ("no-optional-groups", [[(2, ["A","T"])], 1, [], "T"], (0,0,0)),
        ("no-rival", [[(1, ["T"]),(1, ["T"])], 2, [1], "T"], None),
        ("target-can-disappear", [[(2, ["T","A"]),(1, ["B"]),(1, ["C"])], 6, [1], "T"], None)
    ]


def dump(path, obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()+b"\n"
    with path.open("xb") as file:
        file.write(gzip.compress(raw, mtime=0) if path.suffix==".gz" else raw)


def checksums():
    return {f.name+"/"+f.parent.name:sha256(f.read_bytes()).hexdigest() for f in base.FILES}


def canon(rows):
    out={}
    for w in rows:
        a = base.args(w)
        ans, _ = base.truth(*a)
        st = SparseWorld(*a)
        out[w["sha"]] = (pack(ans), bool(st.second() or st.impossible()))
    return out


def order(rows):
    rng = Random(SEED)
    keys = [w["sha"] for w in rows]
    orders = {}
    for key in keys:
        choices = ["SZ"]*3+["ZS"]*3
        rng.shuffle(choices)
        orders[key] = choices
    for rep in range(REPEATS):
        rng.shuffle(keys)
        for key in keys:
            yield rep,key,orders[key][rep]


def zcall(a, shortcuts):
    from weighted import zsolve
    start = time.perf_counter_ns()
    record = zsolve(a, shortcuts, start)
    end = time.perf_counter_ns()
    record[4] -= start
    return record+[end-start]


def scall(a):
    start = time.perf_counter_ns()
    ans = engine.solve(*a, "dijkstra_late")
    elapsed = time.perf_counter_ns()-start
    status = "unsat" if ans is None else "sat"
    return [status, ans, status, ans, elapsed, None, 0, 0, "", elapsed]


def cases(rows):
    return {r["sha"]:base.args(r) for r in rows}


def collect(rows):
    import psutil
    from weighted import z3
    assert z3.get_version()[:3]==(4,15,4)
    engine.World = SparseWorld
    proc = psutil.Process()
    allowed = proc.cpu_affinity()
    assert CPU in allowed
    enabled = gc.isenabled()
    log = dict(fields=FIELDS, audits=[], fixtures=[], warmup=[], raw=[])
    arch = cases(rows)
    proc.cpu_affinity([CPU])
    try:
        log["metadata"] = dict(affinity=proc.cpu_affinity(), model=platform.processor(), os=platform.platform(),
             python=sys.version, solver=z3.get_full_version(), seed=SEED, budget_ns=BUDGET,
             resolution_ns=time.get_clock_info("perf_counter").resolution*1e9, sources=checksums(),
             configuration="Z3 Optimize default weighted MaxSAT and Z3 Solver default certificate",
             time_scope="process warm, independent constructor, no model or formula retained")
        for name,a,_ in fixtures():
            log["fixtures"].append([name, zcall(a, False)])
        for k,a in arch.items():
            log["audits"].append([k,zcall(a,False)])
        for k,a in arch.items():
            log["warmup"].append([k,scall(a),zcall(a,True)])
        log["metadata"]["load_before"] = psutil.cpu_percent(interval=.15)
        gc.disable()
        for rep,k,schedule in order(rows):
            for m in schedule:
                a = arch[k]
                log["raw"].append([rep,k,m,scall(a) if m=="S" else zcall(a,True)])
        log["metadata"]["load_after"] = psutil.cpu_percent(interval=.15)
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    return log


def check_record(rec, ans, allow_short, expect_short=None):
    status, result, istatus, initial, first_ns, shortcut, calls, improved, reason, elapsed=rec
    assert type(elapsed) is int and 0 < first_ns <= elapsed
    assert type(calls) is int and calls >= improved >= 0
    assert shortcut in (None,False,True)
    if expect_short is not None:
        assert shortcut is expect_short
    if not allow_short:
        assert shortcut is not True
    assert istatus in ("sat","unsat","unknown") and status in ("sat","unsat","unknown")
    if status=="unknown":
        assert reason and result is None
    else:
        assert not reason and status==("unsat" if ans is None else "sat") and pack(result)==ans, (rec, ans)
    if istatus=="sat":
        assert initial is not None and len(initial)==3
    else:
        assert initial is None
    if istatus=="unsat":
        assert status=="unsat"
    if shortcut:
        assert not calls and not improved
    elif calls:
        assert istatus=="sat" and initial[0]>0
    return istatus!=("unsat" if ans is None else "sat") or pack(initial)!=ans


def aggregate(rows, log):
    assert log["fields"]==FIELDS and log["metadata"]["sources"]==checksums()
    assert log["metadata"]["affinity"]==[CPU] and log["metadata"]["seed"]==SEED
    assert log["metadata"]["budget_ns"]==BUDGET
    gold = canon(rows)
    fix = fixtures()
    assert len(log["fixtures"])==len(fix)
    for (name, a, predetermined), (other, rec) in zip(fix, log["fixtures"], strict=True):
        answer=pack(base.truth(*a)[0])
        if name!="coupled-repeated-files":
            assert answer==pack(predetermined)
        assert other==name
        check_record(rec, answer, False, False)
    ids=[w["sha"] for w in rows]
    assert [r[0] for r in log["audits"]]==ids==[r[0] for r in log["warmup"]]
    all_audits=Counter(); warm=Counter()
    for (k,z),(k2,s,zfast) in zip(log["audits"],log["warmup"],strict=True):
        assert k==k2
        ans, stop=gold[k]
        mis=check_record(z,ans,False,False)
        all_audits[z[0]]+=1
        all_audits["initial_disagreements"]+=int(mis)
        all_audits["improvements"]+=z[7]
        check_record(s,ans,True)
        check_record(zfast,ans,True,stop)
        warm["S_"+s[0]]+=1
        warm["Z_"+zfast[0]]+=1
    timings=defaultdict(list); tally=defaultdict(Counter)
    actual=iter(log["raw"])
    for rep,k,schedule in order(rows):
        ans,stop=gold[k]
        for m in schedule:
            rr,kk,mm,rec=next(actual)
            assert (rr,kk,mm)==(rep,k,m)
            mis=check_record(rec,ans,True,stop if m=="Z" else None)
            timings[k,m].append(rec)
            t=tally[k,m]
            t[rec[0]]+=1
            t["initial_disagreements"]+=int(mis)
            t["certificate_calls"]+=rec[6]
            t["candidate_improvements"]+=rec[7]
            t["over_budget"]+=int(rec[9]>BUDGET)
    assert next(actual,None) is None
    assert len(timings)==2*len(rows) and all(len(rr)==REPEATS for rr in timings.values())
    def profile(part):
        combined={}
        measure={}
        for m in ("S","Z"):
            counts=Counter()
            for k in part:
                counts.update(tally[k,m])
            combined[m]=dict(counts)
        complete=[k for k in part if all(r[0]!="unknown" for m in ("S","Z") for r in timings[k,m])]
        for label,m,component in (("S","S",9),("Z","Z",9),("Z_candidate","Z",4),("Z_tail","Z",-1)):
            vals=[median([(r[9]-r[4] if component==-1 else r[component])/1000 for r in timings[k,m]]) for k in complete]
            measure[label]={"p50_us":median(vals),"p95_us":base.p95(vals)} if vals else {}
        return {"queries":len(part),"completed_queries":len(complete),"outcomes":combined,"time":measure}
    byfamily={}
    for fam in ("Claude","moatless","codestory"):
        group=[w for w in rows if w["family"]==fam]
        task_names=sorted({w["task"] for w in group})
        fkeys=[w["sha"] for w in group]
        lod=[]
        for t in task_names:
            p=profile([w["sha"] for w in group if w["task"]!=t])
            if p["completed_queries"]!=p["queries"] or not p["queries"]:
                continue
            lod.append(p["time"]["Z"]["p95_us"]-p["time"]["S"]["p95_us"])
        panel_profile=profile(fkeys)
        feasible=sum(gold[k][0] is not None for k in fkeys)
        byfamily[fam]=dict(all=panel_profile,after_shortcuts=profile([k for k in fkeys if not gold[k][1]]),
             queries_feasible=feasible,tasks=len(task_names),loo_complete=len(lod),
             loo_min_Z_minus_S_p95_us=min(lod) if lod else None,loo_max_Z_minus_S_p95_us=max(lod) if lod else None)
    return dict(n=len(rows),repeats=REPEATS,raw_observations=len(log["raw"]),audits=dict(all_audits),
         warmup=dict(warm), fixtures={name:rec[0] for name,rec in log["fixtures"]},panels=byfamily)


if __name__=="__main__":
    rows=base.panel()
    if sys.argv[1:]==["--verify"]:
        out=aggregate(rows,base.read(TIMING))
        assert out==base.read(SUMMARY)
        print("OK offline exhaustive results,",out["n"],"cases;",out["raw_observations"],"measurements")
    elif not sys.argv[1:] or (len(sys.argv)==3 and sys.argv[1]=="--replicate"):
        dest=HERE if not sys.argv[1:] else Path(sys.argv[2]).resolve()
        dest.mkdir(exist_ok=True,parents=True)
        timing=dest/TIMING.name
        summary=dest/SUMMARY.name
        assert not timing.exists() and not summary.exists()
        records=collect(rows)
        dump(timing,records)
        report=aggregate(rows,base.read(timing))
        dump(summary,report)
        print(json.dumps(report,indent=2))
    else:
        raise SystemExit("usage: study.py [--verify | --replicate OUTDIR]")
