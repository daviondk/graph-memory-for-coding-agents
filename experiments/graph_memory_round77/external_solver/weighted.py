"""Weighted partial MaxSAT for an exact second-place withdrawal query."""
from operator import itemgetter
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "graph_memory_round72/smt/.local"))
sys.path.insert(0, str(HERE.parent / "point/sparse"))
import z3
from sparse_world import SparseWorld, engine

BUDGET_NS = 10_000_000_000
PB_LIMIT = 2**31 - 1


def either(a, b):
    if a is True or b is True:
        return True
    if a is False:
        return b
    if b is False:
        return a
    return z3.Or(a, b)


def both(a, b):
    if a is False or b is False:
        return False
    if a is True:
        return b
    if b is True:
        return a
    return z3.And(a, b)


def at_least(terms, rhs):
    total = sum(v for _, v in terms)
    if rhs <= 0:
        return True
    if rhs > total:
        return False
    if total <= PB_LIMIT:
        return z3.PbGe(terms, rhs)
    return z3.Sum([z3.If(var, value, 0) for var, value in terms]) >= rhs


def rank_formula(world, keep):
    support = [dict() for _ in world.keys]
    for j, changes in enumerate(world.changes):
        for file, score, tags in changes:
            support[file][j] = (score, tags.bit_length())
    neg = [z3.Not(var) for var in keep]
    p = world.p
    pinned = [divmod(key, world.stride) for key in world.pinned]
    ps, pt = pinned[p]
    target_present = True if ps else z3.Or([keep[j] for j in support[p]])
    rivals = []
    certain = 0
    for r in world.rivals:
        rs, rt = pinned[r]
        offset = rs - ps
        terms = []
        order = []
        for j in support[r].keys() | support[p].keys():
            rscore, rtag = support[r].get(j, (0, 0))
            pscore, ptag = support[p].get(j, (0, 0))
            diff = rscore - pscore
            if diff > 0:
                terms.append((keep[j], diff))
            elif diff < 0:
                terms.append((neg[j], -diff))
                offset += diff
            if max(rtag, ptag) > max(rt, pt):
                order.append((max(rtag, ptag), j, rtag > ptag))
        tie_win = rt > pt
        for _, j, rival_later in sorted(order):
            tie_win = either(keep[j], tie_win) if rival_later else both(neg[j], tie_win)
        above = either(at_least(terms, 1-offset), both(at_least(terms, -offset), tie_win))
        if above is True:
            certain += 1
        elif above is not False:
            rivals.append((above, 1))
    want = 1 - certain
    if want < 0 or want > len(rivals):
        return False
    if not rivals:
        return target_present
    return both(target_present, z3.PbEq(rivals, want))


def set_remaining(solver, deadline):
    remain = (deadline - time.perf_counter_ns()) // 1_000_000
    if remain < 1:
        return False
    solver.set(timeout=int(remain))
    return True


def witness(model, keep, prices):
    mask = sum(1 << j for j, var in enumerate(keep)
               if not z3.is_true(model.eval(var, model_completion=True)))
    return (sum(v for j, v in enumerate(prices) if mask & (1 << j)), mask.bit_count(), mask)


def result(status, answer, first_status, first_answer, first_at, shortcut=False,
           proof_calls=0, improvements=0, reason=""):
    return [status, answer, first_status, first_answer, first_at, shortcut, proof_calls, improvements, reason]


def zsolve(args, shortcuts, start):
    deadline = start + BUDGET_NS
    events, fixed, groups, target = args
    w = SparseWorld(events, fixed, groups, target)
    prices = engine.prices(events, groups)
    if shortcuts:
        already = w.second()
        if already or w.impossible():
            status, answer = ("sat", (0, 0, 0)) if already else ("unsat", None)
            return result(status, answer, status, answer, time.perf_counter_ns(), True)
    keep = [z3.Bool(f"k{j}") for j in range(w.g)]
    hard = rank_formula(w, keep)
    scale = 1 << w.g
    weights = [((w.g+1)*v+1)*scale+(1 << j) for j, v in enumerate(prices)]
    opt = z3.Optimize()
    opt.add(hard)
    for var, weight in zip(keep, weights):
        opt.add_soft(var, weight=str(weight))
    if not set_remaining(opt, deadline):
        return result("unknown", None, "unknown", None, time.perf_counter_ns(), reason="build deadline")
    checked = opt.check()
    if checked != z3.sat:
        status = str(checked)
        return result(status, None, status, None, time.perf_counter_ns(),
                      reason=opt.reason_unknown() if checked == z3.unknown else "")
    initial = witness(opt.model(), keep, prices)
    first_at = time.perf_counter_ns()
    best = initial
    calls = improvements = 0
    reason = ""
    if best[0]:
        cert = z3.Solver()
        cert.add(hard)
        terms = list(zip(keep, weights))
        # sum(dropped weights) < bound iff sum(kept weights) >= total-bound+1.
        while best[0]:
            bound = (best[0]*(w.g+1)+best[1])*scale+best[2]
            cert.add(at_least(terms, sum(weights)-bound+1))
            if not set_remaining(cert, deadline):
                reason = "certification deadline"
                break
            calls += 1
            q = cert.check()
            if q == z3.unsat:
                break
            if q == z3.unknown:
                reason = cert.reason_unknown()
                break
            better = witness(cert.model(), keep, prices)
            assert better < best
            best = better
            improvements += 1
    return result("unknown" if reason else "sat", None if reason else best, "sat", initial,
                  first_at, proof_calls=calls, improvements=improvements, reason=reason)
