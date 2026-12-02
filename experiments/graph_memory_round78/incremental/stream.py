"""Exact second-rank maintenance for a growing sequence with its newest event fixed."""
from heapq import heappop, heappush
from math import lcm
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round77/point/sparse"))
from sparse_world import SparseWorld, engine


def shortest(world, costs):
    """The same late Dijkstra frontiers, weights and tie breaks as the archived solver."""
    if world.second():
        return (0, 0, 0)
    if world.impossible():
        return None
    planner = engine.Frontier(world, costs)
    queue = [(0, 0, 0)]
    visited = {0}
    while queue:
        price, count, mask = heappop(queue)
        ahead, _ = planner.assess(mask, "dijkstra_late")
        if ahead is True:
            return price, count, mask
        if ahead is None:
            continue
        links = planner.edges(ahead, mask)
        while links:
            bit = links & -links
            links ^= bit
            child = mask | bit
            if child not in visited:
                visited.add(child)
                heappush(queue, (price + costs[bit.bit_length()-1], count+1, child))
    return None


class Rebuild:
    def __init__(self):
        self.events = []
        self.costs = []
        self.groups = []

    def append(self, event):
        if self.events:
            self.groups.append(1 << (len(self.events)-1))
        self.events.append(event)
        self.costs.append(max(1, len(event[1])))

    def query(self, target):
        fixed = 1 << (len(self.events)-1)
        state = SparseWorld(self.events, fixed, self.groups, target)
        return shortest(state, self.costs)


class Maintained:
    second = SparseWorld.second
    impossible = SparseWorld.impossible

    def __init__(self):
        self.ids = {}
        self.scores = []
        self.marks = []
        self.movable = []
        self.changes = []
        self.weights = []
        self.costs = []
        self.scale = 1
        self.positions = 0
        self.dropped = 0

    def append(self, event):
        den, paths = event
        scale = lcm(self.scale, den)
        if scale != self.scale:
            factor = scale // self.scale
            self.scores = [value * factor for value in self.scores]
            self.weights = [value * factor for value in self.weights]
            self.scale = scale
        if self.changes:
            old_bit = 1 << (len(self.changes)-1)
            for file, _ in self.changes[-1]:
                self.movable[file] |= old_bit

        weight = scale // den
        self.weights.append(weight)
        self.costs.append(max(1, len(paths)))
        self.positions += len(paths)
        changes = []
        for pos, path in enumerate(paths):
            file = self.ids.get(path)
            if file is None:
                file = len(self.scores)
                self.ids[path] = file
                self.scores.append(0)
                self.marks.append(0)
                self.movable.append(0)
            # Later events outrank all earlier events on ties; in one row its first file wins.
            bit = 1 << (self.positions - pos - 1)
            self.scores[file] += weight
            self.marks[file] |= bit
            changes.append((file, bit))
        self.changes.append(changes)

    def query(self, target):
        self.p = self.ids[target]
        self.g = len(self.changes)-1
        self.all = (1 << self.g)-1
        self.stride = self.positions+1
        self.keys = [s * self.stride + b.bit_length() for s,b in zip(self.scores,self.marks)]
        self.pinned = [0]*len(self.keys)
        base = self.weights[-1] * self.stride
        for file, bit in self.changes[-1]:
            self.pinned[file] = base + bit.bit_length()
        self.rivals = sorted((i for i in range(len(self.keys)) if i != self.p),
                             key=self.keys.__getitem__, reverse=True)
        try:
            return shortest(self, self.costs)
        finally:
            if self.dropped:
                self.move(0)

    def move(self, mask):
        diff = self.dropped ^ mask
        self.dropped = mask
        while diff:
            bit = diff & -diff
            diff ^= bit
            j = bit.bit_length()-1
            delta = -self.weights[j] if mask & bit else self.weights[j]
            for file, mark in self.changes[j]:
                self.scores[file] += delta
                self.marks[file] ^= mark
                self.keys[file] = self.scores[file] * self.stride + self.marks[file].bit_length()
