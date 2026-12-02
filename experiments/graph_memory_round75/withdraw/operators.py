"""Exact top-three views for one withdrawn history in a frozen two-card memory."""
from fractions import Fraction
from itertools import islice


def blend(freq, text):
    out = list(freq[:1])
    for ranking in (text, freq):
        unique = next((p for p in ranking if p not in out), None)
        if unique is not None:
            out.append(unique)
    return tuple(out)


def top(paths, fk, tk):
    a = tuple(sorted(paths, key=fk.__getitem__)[:3])
    b = tuple(sorted(paths, key=tk.__getitem__)[:3])
    return a, b, blend(a, b)


def raw(snapshot, removed):
    """Reference: rebuild incidences and rational similarities from all surviving events."""
    seen = {}
    for number, (a, b), edits in snapshot["events"]:
        if number == removed:
            continue
        score = Fraction(a,b)
        for path in edits:
            seen.setdefault(path, []).append((number,score))
    fk = {p: (-len(events), -events[-1][0], p) for p, events in seen.items()}
    tk = {p: (-max(score for _, score in events[-2:]), *fk[p]) for p, events in seen.items()}
    return top(seen, fk, tk)


class SnapshotIndex:
    def __init__(self, snapshot, depth=3):
        self.depth = depth
        self.n = len(snapshot["paths"])
        self.counts = [0]*self.n
        self.tails = [[] for _ in range(self.n)]
        self.edits = {}
        ratios = sorted({Fraction(*ratio) for _,ratio,_ in snapshot["events"]})
        order = {ratio:i for i,ratio in enumerate(ratios)}
        for number, ratio, paths in snapshot["events"]:
            self.edits[number] = frozenset(paths)
            assert len(paths) == len(self.edits[number])
            score = order[Fraction(*ratio)]
            for p in paths:
                self.counts[p] += 1
                self.tails[p] = [(number, score), *self.tails[p][:depth-1]]
        self.fk, self.tk = {}, {}
        for p in range(self.n):
            self.fk[p], self.tk[p] = self.keys(p, None)
        self.freq = sorted(self.fk, key=self.fk.__getitem__)
        self.text = sorted(self.tk, key=self.tk.__getitem__)

    def keys(self, p, removed):
        # Called for initial state or for a path actually touched by removed.
        count = self.counts[p] - int(removed is not None)
        if not count:
            return None, None
        remaining = [(n,s) for n,s in self.tails[p] if n != removed]
        freq = (-count, -remaining[0][0], p)
        return freq, (-max(s for _,s in remaining[:2]), *freq)

    def scan(self, removed):
        """Strong full-candidate control. Reuse unchanged scores; re-sort both views."""
        fk, tk = self.fk.copy(), self.tk.copy()
        for p in self.edits[removed]:
            a,b = self.keys(p,removed)
            if a is None:
                del fk[p],tk[p]
            else:
                fk[p],tk[p] = a,b
        return top(fk, fk, tk)

    def affected(self, removed):
        """Merge touched paths with the three leading unaffected paths of each view."""
        changed = self.edits[removed]
        fk, tk = {}, {}
        for p in changed:
            a,b = self.keys(p,removed)
            if a is not None:
                fk[p],tk[p] = a,b
        for p in islice((p for p in self.freq if p not in changed),3):
            fk[p] = self.fk[p]
        for p in islice((p for p in self.text if p not in changed),3):
            tk[p] = self.tk[p]
        freq = tuple(sorted(fk, key=fk.__getitem__)[:3])
        text = tuple(sorted(tk, key=tk.__getitem__)[:3])
        return freq, text, blend(freq,text)
