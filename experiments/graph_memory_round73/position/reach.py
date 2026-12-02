"""Single-address possible second rank with grouped provenance and last-mention ties."""
from collections import Counter
from math import lcm


class Index:
    """Group 0 is always mandatory. Other groups can be switched independently."""

    def __init__(self, events, fixed, groups):
        self.groups = [fixed, *groups]
        assert fixed and sum(mask.bit_count() for mask in self.groups) == len(events)
        assert sum(self.groups) == (1 << len(events)) - 1
        self.names = sorted({p for _, row in events for p in row})
        self.ids = {p: i for i, p in enumerate(self.names)}
        n = len(self.names)
        unit = lcm(*(width for width, _ in events))
        stride = max(len(row) for _, row in events) + 1
        self.score = [[0] * n for _ in self.groups]
        self.tag = [[0] * n for _ in self.groups]
        for j, mask in enumerate(self.groups):
            for i, (width, row) in enumerate(events):
                if mask & (1 << i):
                    for position, name in enumerate(row):
                        p = self.ids[name]
                        self.score[j][p] += unit // width
                        self.tag[j][p] = (i + 1) * stride - position
        # A bit represents one group's latest occurrence, in chronological order for that file.
        self.tags = [[] for _ in self.names]
        self.changes = [[] for _ in self.groups]
        for p in range(n):
            entries = sorted((row[p], j) for j, row in enumerate(self.tag) if row[p])
            self.tags[p] = [0] + [tag for tag, _ in entries]
            for bit, (_, j) in enumerate(entries):
                self.changes[j].append((p, self.score[j][p], 1 << bit))
        self.all_groups = list(range(len(self.groups)))
        self.last = [max(col) for col in zip(*self.tag)]

    def state(self, chosen):
        scores = [0] * len(self.names)
        marks = scores.copy()
        mask = 0
        for j in chosen:
            mask |= self.groups[j]
            for i, delta, bit in self.changes[j]:
                scores[i] += delta
                marks[i] |= bit
        return scores, marks, mask

    def leader(self, scores, marks, p):
        value = scores[p]
        if not value:
            return -1
        tag = self.tags[p][marks[p].bit_length()]
        leader = -1
        for r, score in enumerate(scores):
            if score > value or (score == value and self.tags[r][marks[r].bit_length()] > tag):
                if leader != -1:
                    return -1
                leader = r
        return leader

    def walk(self, base, residual, p, q, stats):
        scores, marks, mask = self.state(base)
        for k in range(1 << len(residual)):
            if k:
                j = residual[(k & -k).bit_length() - 1]
                sign = -1 if mask & self.groups[j] else 1
                mask ^= self.groups[j]
                for r, delta, bit in self.changes[j]:
                    scores[r] += sign * delta
                    marks[r] ^= bit
            stats["worlds"] += 1
            leader = self.leader(scores, marks, p)
            if leader >= 0 and (q is None or q == leader):
                return mask
        return None

    def endpoints(self, p):
        for chosen in ([0], self.all_groups):
            scores, marks, mask = self.state(chosen)
            if self.leader(scores, marks, p) >= 0:
                return mask
        return None


def anchored(index, p, stats, force=True):
    rivals = [r for r in range(len(index.names)) if r != p]
    for anchor, row in enumerate(index.tag):
        tag = row[p]
        if not tag or index.tag[0][p] > tag:
            continue
        base = [0] if not anchor else [0, anchor]
        free = [j for j in index.all_groups[1:] if j != anchor and index.tag[j][p] < tag]
        amount, marks, _ = index.state(base)
        high = [index.tags[r][m.bit_length()] > tag for r, m in enumerate(marks)]
        for q in rivals:
            stats["pairs"] += 1
            upper = amount[q] - amount[p] + sum(max(0, index.score[j][q] - index.score[j][p]) for j in free)
            if upper < 0 or (upper == 0 and not high[q] and not any(index.tag[j][q] > tag for j in free)):
                stats["bound_skips"] += 1
                continue
            on = base.copy()
            remaining = []
            for j in free:
                if not force:
                    remaining.append(j)
                    continue
                delta = index.score[j]
                dp, dq = delta[p], delta[q]
                outsiders = (r for r in rivals if r != q)
                if dq <= dp and (dq < dp or index.tag[j][q] <= tag or high[q]) and all(delta[r] >= dp for r in outsiders):
                    stats["forced_off"] += 1
                elif dq >= dp and all(delta[r] < dp or (delta[r] == dp and (index.tag[j][r] <= tag or high[r]))
                                      for r in rivals if r != q):
                    on.append(j)
                    stats["forced_on"] += 1
                else:
                    remaining.append(j)
            stats["free"] += len(remaining)
            witness = index.walk(on, remaining, p, q, stats)
            if witness is not None:
                return witness
    return None


def decide(index, name, method):
    p = index.ids[name]
    stats = Counter()
    witness = index.endpoints(p)
    if witness is not None:
        stats["endpoint"] = 1
    elif method == "gray":
        witness = index.walk([0], index.all_groups[1:], p, None, stats)
    elif method in ("anchored", "forced"):
        witness = anchored(index, p, stats, method == "forced")
    else:
        raise ValueError(method)
    return witness, stats
