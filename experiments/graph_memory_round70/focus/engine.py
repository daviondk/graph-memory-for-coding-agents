"""Causal expert aggregation. File address 0 is reserved for the unknown-target category."""
from collections import deque
from fractions import Fraction


class Focus:
    def __init__(self):
        self.current = None
        self.read_recent = {}
        self.search_recent = {}
        self.experts = deque(maxlen=16)
        self.clock = 0

    def search(self, paths):
        assert len(paths) == len(set(paths)) and 0 not in paths
        self.clock += 1
        for offset,p in enumerate(paths):
            self.search_recent[p] = (-self.clock,offset)
        self.experts.append(dict(paths=tuple(paths),read=set(),w_drop=Fraction(1),w_keep=Fraction(1)))

    def state(self):
        current = self.current
        recent = [p for p in reversed(self.read_recent) if p!=current]
        recset = set(recent)
        unvisited = sorted((p for p in self.search_recent if p not in recset and p!=current),key=self.search_recent.get)
        base = recent+unvisited
        weights = {p:Fraction(1,i) for i,p in enumerate(base+[0],1)}
        normalizer = sum(weights.values())
        back = {p:w/normalizer for p,w in weights.items()}
        sets = {}
        for drop in (False,True):
            sets[drop] = [
                tuple(p for p in e["paths"] if p!=current and (not drop or p not in e["read"]))
                for e in self.experts
            ]
        return recent, base, back, sets

    def mixtures(self, back, sets):
        output = {"background":back}
        for drop, key in ((True,"drop"),(False,"keep")):
            for adapt in (False,True):
                arm = ("updated_" if adapt else "equal_") + key
                if not self.experts:
                    output[arm] = back
                    continue
                ws = [e["w_"+key] if adapt else Fraction(1) for e in self.experts]
                norm = sum(ws)
                # Factor the common background out of every expert.
                mass = sum(w if not paths else w/2 for w,paths in zip(ws,sets[drop]))
                scores = {p:mass*f for p,f in back.items()}
                for w,paths in zip(ws,sets[drop]):
                    if paths:
                        delta = w/(2*len(paths))
                        for p in paths:
                            scores[p] += delta
                output[arm] = {p:w/norm for p,w in scores.items()}
        return output

    def forecast(self, snapshot):
        recent,base,back,sets = snapshot
        mixture = self.mixtures(back,sets)
        orders = {name:sorted(base,key=v.get,reverse=True) for name,v in mixture.items()}
        orders["mru"] = recent
        def retrieved(n):
            seen = {}
            for e in list(self.experts)[-n:][::-1]:
                for p in e["paths"]:
                    if p!=self.current:
                        seen[p] = None
            return list(dict.fromkeys([*seen,*recent]))
        orders["last_mru"] = retrieved(1)
        orders["three_mru"] = retrieved(3)
        orders["last_mru_tail"] = list(dict.fromkeys(orders["last_mru"]+base))
        # Alignment is prefix-derived; probabilities include UNKNOWN as the final entry.
        probabilities = {arm:[float(v[p]) for p in base+[0]] for arm,v in mixture.items()}
        return dict(orders=orders, probabilities=probabilities, searches=len(self.experts),
                    competing=len({frozenset(s) for s in sets[True] if s})>=2,
                    unequal_weights=len({e["w_drop"] for e in self.experts})>=2)

    def observe(self, target, snapshot):
        _,_,back,sets = snapshot
        if self.current is not None and target!=self.current:
            observed = target if target in back else 0
            for drop,key in ((True,"w_drop"),(False,"w_keep")):
                for e,ps in zip(self.experts,sets[drop]):
                    if ps:
                        multiplier = Fraction(1,2)
                        if observed in ps:
                            multiplier += Fraction(1,2*len(ps))/back[observed]
                        e[key] *= multiplier
        for e in self.experts:
            e["read"].add(target)
        self.read_recent.pop(target,None)
        self.read_recent[target] = None
        self.current = target
