"""Exact weighted withdrawals without materializing the world lattice."""
from heapq import heappop, heappush
from math import inf
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
R75 = HERE.parents[1] / "graph_memory_round75"
sys.path.insert(0, str(R75 / "rivals_cold"))
from search import World, pick_pair

MODES = ("dijkstra_late", "dijkstra_early", "astar")


def prices(events, groups):
    return [max(1, sum(len(row) for i, (_, row) in enumerate(events) if group & (1 << i)))
            for group in groups]


class Frontier:
    def __init__(self, state, costs):
        self.state = state
        self.costs = costs
        self.cheap = {0: inf}

    def cheapest(self, bits):
        cache = self.cheap
        if bits not in cache:
            left = bits
            best = inf
            while left:
                one = left & -left
                best = min(best, self.costs[one.bit_length() - 1])
                left ^= one
            cache[bits] = best
        return cache[bits]

    def assess(self, mask, mode):
        w = self.state
        w.move(mask)
        value = w.keys[w.p]
        if not value:
            return None, inf
        above = [i for i, v in enumerate(w.keys) if v > value]
        if len(above) == 1:
            return True, 0
        active = w.all ^ mask
        if not above:
            sources = active & w.movable[w.p]
            if not sources:
                return None, inf
            return (), self.cheapest(sources) if mode == "astar" else 0
        # The second largest cost is a lower bound even when two rivals share a source.
        if mode == "astar":
            first = second = 0
            for r in above:
                low = self.cheapest(w.movable[r] & active)
                if low >= first:
                    second, first = first, low
                elif low > second:
                    second = low
            if second == inf:
                return None, inf
            h = second
        else:
            if sum(not (w.movable[r] & active) for r in above) >= 2:
                return None, inf
            h = 0
        above.sort(key=w.keys.__getitem__, reverse=True)
        return above, h

    def edges(self, above, mask):
        w = self.state
        active = w.all ^ mask
        if not above:
            return w.movable[w.p] & active
        return pick_pair(w, above, active)[2]


def solve(events, fixed, groups, target, mode, stats=None):
    if mode not in MODES:
        raise ValueError(mode)
    w = World(events, fixed, groups, target)
    costs = prices(events, groups)
    already_second = w.second()
    if already_second or w.impossible():
        if stats is not None:
            stats["assessed"] += 1
            stats["shortcut"] += 1
        return (0, 0, 0) if already_second else None
    planner = Frontier(w, costs)
    todo, seen = [], set()
    late = mode == "dijkstra_late"

    def queue(mask, g, n):
        if mask in seen:
            return
        seen.add(mask)
        if late:
            above, h = None, 0
        else:
            above, h = planner.assess(mask, mode)
            if stats is not None:
                stats["assessed"] += 1
            if above is None:
                return
        heappush(todo, (g + h, g, n, mask, above))
        if stats is not None:
            stats["pushed"] += 1
            stats["peak_queue"] = max(stats["peak_queue"], len(todo))

    queue(0, 0, 0)
    while todo:
        _, g, n, mask, above = heappop(todo)
        if stats is not None:
            stats["popped"] += 1
        if late:
            above, _ = planner.assess(mask, mode)
            if stats is not None:
                stats["assessed"] += 1
            if above is None:
                continue
        if above is True:
            return g, n, mask
        if stats is not None:
            stats["expanded"] += 1
        links = planner.edges(above, mask)
        while links:
            bit = links & -links
            links ^= bit
            if stats is not None:
                stats["candidate_edges"] += 1
            queue(mask | bit, g + costs[bit.bit_length() - 1], n + 1)
    return None
