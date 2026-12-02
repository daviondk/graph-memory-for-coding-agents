"""Paired cold-build and compiled-index measurements; independently validate each timing receipt."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import platform
import random
import sys
import winreg

from panel import HERE, R72, legal, prepare, read, reference, save
from reach import Index, decide
sys.path.insert(0, str(R72/"smt"/".local"))
import z3

METHODS = ("gray","anchored","forced","z3")


def solve_smt(index, name):
    p = index.ids[name]
    mask = index.endpoints(p)
    if mask is not None:
        return mask, {"endpoint": 1}
    flags = [None] + [z3.Bool(f"g{i}") for i in index.all_groups[1:]]
    keys, values = [], []
    stride = max(index.last) + 1
    for r in range(len(index.names)):
        value = index.score[0][r]
        latest = index.tag[0][r]
        for tag, j in sorted((index.tag[j][r], j) for j in index.all_groups[1:] if index.score[j][r]):
            value += z3.If(flags[j], index.score[j][r], 0)
            if tag > index.tag[0][r]:
                latest = z3.If(flags[j], tag, latest)
        keys.append(value * stride + latest)
        values.append(value)
    solver = z3.Solver()
    solver.set(timeout=3000)
    solver.add(values[p] > 0)
    ahead = [(z3.BoolVal(k > keys[p]) if isinstance(k > keys[p],bool) else k > keys[p], 1)
             for r,k in enumerate(keys) if r != p]
    solver.add(z3.PbEq(ahead,1) if ahead else z3.BoolVal(False))
    result = solver.check()
    if result == z3.unknown:
        return None, {"unknown": solver.reason_unknown()}
    if result == z3.unsat:
        return None, {}
    model = solver.model()
    return index.groups[0] | sum(index.groups[j] for j in index.all_groups[1:] if z3.is_true(model.eval(flags[j]))), {}


def run_one(row, method):
    start = perf_counter_ns()
    index = Index(row["events"],row["fixed"],row["groups"])
    ready = perf_counter_ns()
    mask, stats = solve_smt(index,row["p"]) if method == "z3" else decide(index,row["p"],method)
    end = perf_counter_ns()
    return dict(key=row["key"],method=method,build=ready-start,query=end-ready,
                total=end-start,mask=mask,stats=dict(stats))


def schedule(roster):
    rng = random.Random(73112)
    tasks = [(r,m) for r in roster for m in METHODS]
    for phase in range(6):
        rng.shuffle(tasks)
        yield from ((phase,r,m) for r,m in tasks)


def summarize(roster, records):
    lookup = {r["key"]: r for r in roster}
    facts = {}
    for key, r in lookup.items():
        masks = set(legal(r["groups"],r["fixed"]))
        prepared = prepare(r["events"])
        winners = {m for m in masks if reference(prepared,m)[1:2] == [r["p"]]}
        facts[key] = (masks, winners)
    groups = defaultdict(list)
    for t in records:
        masks, winners = facts[t["key"]]
        if "unknown" not in t["stats"]:
            assert (t["mask"] is not None) == bool(winners)
            assert t["mask"] is None or t["mask"] in winners
        groups[(t["key"],t["method"])].append(t)
    def quantile(vals, level):
        vals=sorted(vals)
        x=(len(vals)-1)*level
        a=int(x)
        return vals[a]+(vals[min(a+1,len(vals)-1)]-vals[a])*(x-a)
    out = {}
    for mode in ("all","unresolved","long_unresolved"):
        for method in METHODS:
            chosen = [vs for (_,m),vs in groups.items() if m == method and
                      (mode == "all" or not vs[0]["stats"].get("endpoint")) and
                      (mode != "long_unresolved" or len(lookup[vs[0]["key"]]["groups"])>=9)]
            if not chosen:
                continue
            cell = dict(n=len(chosen),unknown=sum("unknown" in t["stats"] for vs in chosen for t in vs),
                        reachable=sum(bool(facts[vs[0]["key"]][1]) for vs in chosen),
                        remaining_masks=sum(vs[0]["stats"].get("worlds",0) for vs in chosen))
            for part in ("build","query","total"):
                values = [median(t[part] for t in vs)/1000 for vs in chosen]
                cell[part+"_us"] = [round(quantile(values,p),3) for p in (0.50,0.95)]
            out[mode+"/"+method] = cell
    assert len(records) == len(roster)*len(METHODS)*5
    assert all(len(vs) == 5 for vs in groups.values())
    return out


if __name__ == "__main__":
    roster = read(HERE/"timing-panel.json.gz")
    check = "--verify" in sys.argv
    if check:
        records = read(HERE/"raw-timing.json.gz")
        assert [(a["phase"],a["key"],a["method"]) for a in records] == [
            (i,r["key"],m) for i,r,m in schedule(roster) if i]
    else:
        records = []
        for phase,r,m in schedule(roster):
            t = run_one(r,m)
            if phase:
                records.append(dict(t,phase=phase))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
        env = dict(cpu=cpu,platform=platform.platform(),python=platform.python_version(),z3=z3.get_version_string(),
                   files={p:sha256((HERE/p).read_bytes()).hexdigest() for p in
                          ("reach.py","timing.py","timing-panel.json.gz")})
        save(HERE/"timing-environment.json",env)
        save(HERE/"raw-timing.json.gz",records)
    res=summarize(roster,records)
    save(HERE/"timing-summary.json",res,check)
    for name,value in res.items():
        print(name,value,flush=True)
