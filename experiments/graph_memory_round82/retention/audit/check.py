"""Audit protection trajectories against physical occurrence sets, using only small generated histories."""
import ast
from fractions import Fraction
from itertools import product
from pathlib import Path
from random import Random


def load_policy():
    # Isolate the implementation under review from its archive loader and top-three oracle.
    path = Path(__file__).resolve().parents[1] / "evaluate.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {"check","mask_prices","transform","replay"}
    constants = {"INF","POLICIES"}
    tree.body = [node for node in tree.body if
                 (isinstance(node,ast.FunctionDef) and node.name in names) or
                 (isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)
                  and node.targets[0].id in constants)]
    namespace = {}
    exec(compile(tree,str(path),"exec"),namespace)
    return namespace["replay"],namespace["POLICIES"]


def rank(events,evidence):
    scores,last = {},{}
    for i,j in evidence:
        p = events[i][j]
        scores[p] = scores.get(p,Fraction())+Fraction(1,len(events[i]))
        last[p] = max(last.get(p,(-1,0)),(i,-j))
    return tuple(sorted(scores,key=lambda p:(scores[p],last[p]),reverse=True)[:3])


def states(events,starts):
    steps,admissible,answers = [],[],[]
    phases = []
    for t,event in enumerate(events):
        if starts[t]:
            phases.append(set())
        phases[-1].update((t,j) for j in range(len(event)))
        pin = 1 << (len(phases)-1)
        worlds = {}
        for m in range(pin):
            held = set(phases[-1])
            for i,phase in enumerate(phases[:-1]):
                if m & (1 << i):
                    held.update(phase)
            worlds[m] = frozenset(held)
        ranked = {m:rank(events,held) for m,held in worlds.items()}
        full = ranked[pin-1]
        good = [m for m,held in worlds.items() if all(set(ranked[w])==set(full)
                                                      for w,other in worlds.items() if held<=other)]
        steps.append(dict(prices=[len(p) for p in phases[:-1]],current=len(phases[-1]),new=len(event),valid=good))
        admissible.append({m|pin:worlds[m] for m in good})
        answers.append((full,ranked[0]))
    return steps,admissible,answers


def physical_cost(history,weight):
    previous,price = frozenset(),0
    for current in history:
        price += len(current)+weight*len(current-previous)
        previous = current
    return price


def audit(events,starts,replay,policies):
    steps,options,_ = states(events,starts)
    tested = 0
    for weight in (0,1,4,16):
        totals,trace = replay(steps,weight)
        previous = dict.fromkeys((*policies,"Offline"),frozenset())
        counters = {p:[0,0] for p in previous}
        for t,allowed in enumerate(options):
            # Independently enumerate complete feasible physical trajectories ending at each candidate.
            best_prefix = {m:min(physical_cost((*hist,held),weight)
                                 for hist in product(*(s.values() for s in options[:t])))
                           for m,held in allowed.items()}
            for policy,record in trace[t].items():
                chosen,occupied,admitted = record
                held = allowed[chosen]
                old = previous[policy]
                assert (occupied,admitted) == (len(held),len(held-old))
                if policy != "Offline":
                    def key(m):
                        renter = len(allowed[m])
                        enter = len(allowed[m]-old)
                        if policy=="MinRent":
                            return renter,m
                        if policy=="StickyMinRent":
                            return renter,enter,m
                        if policy=="Myopic":
                            return renter+weight*enter,renter,m
                        return best_prefix[m]+weight*enter,renter,m
                    assert chosen == min(allowed,key=key)
                counters[policy][0] += occupied
                counters[policy][1] += admitted
                previous[policy] = held
            tested += len(allowed)
        assert counters == totals
        rent,admitted = totals["Offline"]
        assert rent+weight*admitted == min(best_prefix.values())
    return tested


def main():
    replay,policies = load_policy()
    b,c = (0,1,2),(0,3)
    signatures = []
    checked = 0
    for first in ((0,1,2,3),(0,1,2,4)):
        events = [first,b,c]
        starts = [True,True,False]
        steps,opts,answers = states(events,starts)
        _,online = replay(steps,4)
        assert answers[0][0] == answers[1][0] == b
        assert steps[1]["valid"] == [0,1] and answers[2][1] == (0,3,1)
        assert all(online[1][p]==[2,3,3] for p in policies)
        signatures.append((answers[2][0],steps[2]["valid"],online[2]["Myopic"]))
        checked += audit(events,starts,replay,policies)
    assert signatures == [((0,3,1),[0,1],[2,5,2]),((0,1,2),[1],[3,9,6])]
    rng = Random(820229)
    for _ in range(160):
        n = rng.randrange(1,6)
        events = [tuple(rng.sample(range(7),rng.randrange(1,6))) for _ in range(n)]
        starts = [True]+[rng.random()<.58 for _ in range(n-1)]
        checked += audit(events,starts,replay,policies)
    print("162 histories, four admission prices,",checked,"prefix end states checked.")
    print("Witness outputs (full ranking, feasible optional masks, Myopic [physical mask, rent, admitted]):",signatures)


if __name__=="__main__":
    main()
