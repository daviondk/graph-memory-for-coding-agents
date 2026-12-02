"""Normalized SQLite inputs, full native queries, and independent rational validation."""
from collections import defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from math import lcm
from pathlib import Path
from random import Random
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R80 = EXP / "graph_memory_round80/margin"
ROSTER = EXP / "graph_memory_round75/transfer/roster.json.gz"
LEDGER = R80 / "answers.json.gz"
sys.path.insert(0, str(R80 / "sparse"))
from linear import packed, sparse

SQL = {name: (HERE / (name + ".sql")).read_text(encoding="utf-8")
       for name in ("schema", "index", "worlds", "prefix")}
METHODS = ("WorldsSQL", "LeaderWorldsSQL", "PrefixSQL", "PackedPy", "SparsePy")


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return sha256(raw).hexdigest()


def load_cases():
    ledger = read(LEDGER)
    cases = {}
    for w in read(ROSTER):
        uid = "short-" + w["key"]
        if uid not in ledger:
            continue
        past = ledger[uid]
        assert past["panel"] == "short" and past["family"] == w["family"]
        cases[uid] = w["events"], w["fixed"], w["groups"]
    assert len(cases) == 80
    return dict(sorted(cases.items())), {uid: ledger[uid] for uid in cases}


def connect(case):
    events, fixed, groups = case
    if len(groups) > 8:
        raise ValueError("This SQL implementation supports at most eight optional groups.")
    if not fixed:
        raise ValueError("At least one search event must remain fixed.")
    scale = lcm(*(den for den, _ in events))
    stride = 1 + max(len(row) for _, row in events)
    # All per-file sums, differences and prefix gains fit if total votes fit.
    # A tag uses an event index and position. A mask/encoded answer fits in 12 bits.
    if max(sum(len(row) * (scale // den) for den, row in events), len(events) * stride) >= 1 << 63:
        raise ValueError("The exact input would overflow SQLite's signed 64-bit integers.")
    owner = [-1] * len(events)
    used = fixed
    for j, mask in enumerate(groups):
        if not mask or mask & used:
            raise ValueError("Sources must be disjoint, nonempty groups of events.")
        used |= mask
        while mask:
            bit = mask & -mask
            owner[bit.bit_length()-1] = j
            mask ^= bit
    if used != (1 << len(events))-1:
        raise ValueError("The group masks do not partition the events.")
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SQL["schema"])
        rows = ((i, pos, owner[i], p, scale // den, (i+1) * stride - pos)
                for i, (den, paths) in enumerate(events) for pos, p in enumerate(paths))
        conn.executemany("INSERT INTO mention VALUES (?,?,?,?,?,?)", rows)
        conn.executescript(SQL["index"])
        return conn
    except BaseException:
        conn.close()
        raise


def python_rows(impl, case):
    leader, masks = impl(case)
    return [(leader, p, None if mask is None else mask.bit_count(), mask) for p, mask in sorted(masks.items())]


def runners(conn, case):
    worlds = 1 << len(case[2])
    return {
        "WorldsSQL": lambda: conn.execute(SQL["worlds"], {"world_count":worlds, "prune":0}).fetchall(),
        "LeaderWorldsSQL": lambda: conn.execute(SQL["worlds"], {"world_count":worlds, "prune":1}).fetchall(),
        "PrefixSQL": lambda: conn.execute(SQL["prefix"]).fetchall(),
        "PackedPy": lambda: python_rows(packed, case),
        "SparsePy": lambda: python_rows(sparse, case),
    }


def reference(case):
    events, fixed, groups = case
    ranks = []
    for dropped in range(1 << len(groups)):
        live = fixed
        for j, source in enumerate(groups):
            if not dropped & (1 << j):
                live |= source
        score = defaultdict(Fraction)
        latest = {}
        for i, (den, paths) in enumerate(events):
            if live & (1 << i):
                for k, p in enumerate(paths):
                    score[p] += Fraction(1, den)
                    latest[p] = (i, -k)
        ranks.append(sorted(score, key=lambda p:(score[p], latest[p]), reverse=True))
    leader = ranks[0][0]
    wins = {p: set() for p in ranks[0][1:]}
    for mask, order in enumerate(ranks):
        for rival in order:
            if rival == leader:
                break
            wins[rival].add(mask)
    return leader, wins


def validate(conn, case, archived=None):
    leader, wins = reference(case)
    distance = {p:min((m.bit_count() for m in worlds), default=None) for p, worlds in wins.items()}
    if archived is not None:
        assert archived["leader"] == leader and distance == {int(p):v for p,v in archived["costs"].items()}
    fingerprints = {}
    for name, run in runners(conn, case).items():
        rows = run()
        assert [p for _,p,_,_ in rows] == sorted(wins)
        for top, p, cost, mask in rows:
            assert top == leader and cost == distance[p]
            if cost is None:
                assert mask is None
            else:
                assert mask in wins[p] and mask.bit_count() == cost, (name, p, mask)
        fingerprints[name] = digest(rows)
    events, fixed, groups = case
    optional = sum(any(leader in paths and group & (1 << i) for i, (_,paths) in enumerate(events))
                   for group in groups)
    return {"rivals":len(wins), "reachable":sum(v is not None for v in distance.values()),
            "groups":len(groups), "leader_groups":optional, "worlds":1 << len(groups),
            "leader_worlds":1 << optional, "events":len(events),
            "mentions":sum(len(r) for _,r in events),
            "group_rows":conn.execute("SELECT COUNT(*) FROM group_stats").fetchone()[0],
            "answer_sha256":fingerprints}


def fixture_audit():
    rng = Random(813170)
    fixtures = [
        ([(1,[1]), (1,[2]), (1,[1]), (1,[2]), (2,[3,4])], 16, [5,10]),
        ([(2,[1,2]), (2,[2,1]), (1,[3])], 4, [1,2]),
        ([(1,[1]), (2,[2,3])], 2, [1]),
        ([(3,[1,2,3])], 1, []),
    ]
    for _ in range(100):
        n = rng.randrange(2, 9)
        events = []
        for _ in range(n):
            width = rng.randrange(1, 5)
            events.append((width + rng.randrange(3), rng.sample(range(8), width)))
        assignment = [rng.randrange(-1, 4) for _ in range(n-1)] + [-1]
        by_group = defaultdict(int)
        for i,j in enumerate(assignment):
            by_group[j] |= 1 << i
        fixed = by_group.pop(-1)
        fixtures.append((events, fixed, list(by_group.values())))
    rows = []
    for case in fixtures:
        conn = connect(case)
        try:
            rows.append(validate(conn, case))
        finally:
            conn.close()
    return {"cases":len(rows), "rivals":sum(r["rivals"] for r in rows), "sha256":digest(rows)}
