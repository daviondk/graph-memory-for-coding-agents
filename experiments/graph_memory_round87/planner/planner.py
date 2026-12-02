"""One physical cache; choose its layout just before the first loss of a resident row."""
from collections import Counter
import importlib.util
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
R86 = ROOT / "graph_memory_round86"
sys.path.insert(0, str(R86 / "pushdown"))
spec = importlib.util.spec_from_file_location("r87_archive", R86 / "pushdown" / "study.py")
push = importlib.util.module_from_spec(spec)
spec.loader.exec_module(push)

DIRECT = ("InternPool", "HybridLRU", "PlusBoth")


def row_budget(words):
    return min(26, (52 * len(words) + 7) // 8)


def size(plan):
    data = push.image(plan)
    return len(data) if isinstance(data, bytes) else sum(map(len, data))


class PrefixPlanner:
    def __init__(self, choose):
        self.choose = choose
        self.plan = push.make("InternPool", 29)
        self.control = bytearray([0, 0, 0])
        self.receipt = None
        self.work = Counter()

    def fits(self, words):
        plan = self.plan
        resident = plan.unpack()
        assert len(resident) == len(plan.widths)
        key = len(plan.widths)
        plan.widths.append(len(words))
        try:
            candidate = plan.pack(resident + [(key, push.previous.raw(words))])
        finally:
            plan.widths.pop()
        self.work.update(trial_packs=1, trial_rows=len(resident) + 1,
                         trial_packed_bytes=len(candidate))
        return len(candidate) <= plan.cap + row_budget(words)

    def commit(self, words):
        old = self.plan
        resident = old.unpack()
        known = {f for k, body in resident for f in push.previous.unraw(body, old.widths[k])}
        _, opens, hits = self.control
        x = [math.log1p(len(resident)), len(words) / 20, sum(f in known for f in words) / len(words),
             math.log1p(opens), hits / max(opens, 1)]
        choice = self.choose(tuple(x))
        assert choice in DIRECT[:2]
        self.receipt = dict(x=x, choice=choice, image_bytes=len(old.image), prefix_sources=len(resident),
                            opens=opens, hits=hits)
        if choice == "HybridLRU":
            next_plan = push.make("HybridLRU", 31)
            next_plan.widths = old.widths
            next_plan.image = old.image
            next_plan.sketches = [None] * len(old.widths)
            next_plan.cap = old.cap + 2
            assert next_plan.serialize() is old.image
            self.plan = next_plan
        else:
            old.cap += 2
            old.extra = 31
        self.control = bytearray([1 if choice == "InternPool" else 2])
        assert self.plan.unpack() == resident

    def write(self, words):
        if self.control[0] == 0 and not self.fits(words):
            self.commit(words)
        self.plan.write(words)

    def read(self, file, archive, meter):
        result = push.lookup(self.plan, file, archive, True, meter)
        if not self.control[0] and self.plan.widths:
            assert meter.get("sql", 0) == 0
            self.control[1] = min(255, self.control[1] + 1)
            self.control[2] = min(255, self.control[2] + bool(result))
        return result

    def check(self, limit):
        actual = size(self.plan) + len(self.control)
        assert actual <= limit
        assert self.plan.cap + len(self.control) == limit
        if self.control[0] == 0:
            assert len(self.plan.unpack()) == len(self.plan.widths)
        return actual


def replay(searches, opens, direct=None, choose=None):
    assert (direct is None) != (choose is None)
    if choose:
        runner = PrefixPlanner(choose)
    else:
        plan = push.make(direct, 32)
    archive = push.Archive()
    history = []
    order = [(time, "write", tuple(words)) for time, words in searches]
    order += [(start, "read", file) for start, end, file in opens]
    order.sort()
    assert len({t for t, _, _ in order}) == len(order)
    budget = 32
    # The begin and end frames include each direction's four-byte length.
    traffic = 21
    reads = hits = peak = 0
    totals = Counter()
    try:
        for tick, action, value in order:
            if action == "write":
                key = len(history)
                assert 1 <= len(value) <= 20 and len(value) == len(set(value))
                archive.write(key, value, [])
                history.append(value)
                budget += row_budget(value)
                traffic += 12 + len(push.previous.raw(value))
                if choose:
                    runner.write(value)
                else:
                    plan.write(value)
            else:
                q = value
                m = Counter()
                actual = runner.read(q, archive, m) if choose else push.lookup(plan, q, archive, True, m)
                # Independent event-time oracle includes precisely the results already received.
                expected = [(k, tuple(row)) for k, (end, row) in enumerate(searches) if end < tick and q in row]
                assert actual == expected
                reads += bool(history)
                hits += len(actual)
                traffic += m["request"] + m["response"] + 10 * m["sql"]
                totals.update(m)
            occupied = runner.check(budget) if choose else size(plan)
            assert occupied <= budget
            peak = max(peak, occupied)
        assert archive.finish().get("selects", 0) == totals["sql"]
    finally:
        archive.db.close()
    return dict(reads=reads, hits=hits, sql=totals["sql"], bytes=traffic, peak=peak,
                gate=runner.receipt if choose else None, work=dict(runner.work) if choose else {})


def cost(row, latency):
    """Modeled microseconds per open at 32 KiB/s; latency is extra ms per SELECT."""
    return ((1e6 / 32768) * row["bytes"] + 1000 * latency * row["sql"]) / row["reads"]
