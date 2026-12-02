"""Exact minimum source-group withdrawals required for each rival to beat the initial leader."""
from math import lcm


def layout(events, fixed, groups):
    owner = [-1] * len(events)
    seen = fixed
    for j, mask in enumerate(groups):
        assert mask and not seen & mask
        seen |= mask
        while mask:
            bit = mask & -mask
            owner[bit.bit_length()-1] = j
            mask ^= bit
    assert seen == (1 << len(events))-1 and fixed
    scale = lcm(*(width for width, _ in events))
    return owner, scale


def scalar_keys(events, owner, scale, dropped=0):
    """Scores and last occurrences, evaluated directly on retained observations."""
    keys = {}
    for seq, (width, paths) in enumerate(events):
        group = owner[seq]
        if group >= 0 and dropped & (1 << group):
            continue
        for position, path in enumerate(paths):
            score = keys.get(path, (0,0,0))[0] + scale // width
            keys[path] = (score, seq+1, -position)
    return keys


def worlds(case):
    events, fixed, groups = case
    owner, scale = layout(*case)
    full = scalar_keys(events, owner, scale)
    target = max(full, key=full.get)
    rivals = {p: None for p in full if p != target}
    for mask in range(1, 1 << len(groups)):
        cardinality = mask.bit_count()
        keys = scalar_keys(events, owner, scale, mask)
        leader_key = keys.get(target, (0,0,0))
        for p, score in keys.items():
            if score > leader_key and (rivals[p] is None or cardinality < rivals[p].bit_count()):
                rivals[p] = mask
    return target, rivals


def first_crossing(value, costs, *, strict=True, initial=0):
    """Minimize number of withdrawals. costs contains their positive improvements."""
    mask = initial
    if value > 0 or (not strict and value == 0):
        return mask
    for gain, group in sorted(costs, reverse=True):
        value += gain
        mask |= 1 << group
        if value > 0 or (not strict and value == 0):
            return mask
    return None


def solve_signed(row):
    total = sum(row.values())
    gains = [( -delta, group) for group, delta in row.items() if group >= 0 and delta < 0]
    return first_crossing(total, gains)


def packed(case):
    events, fixed, groups = case
    owner, scale = layout(*case)
    bits = sum(len(paths) for _, paths in events)
    by_path = {}
    totals = {}
    offset = 0
    for seq, (den, paths) in enumerate(events):
        offset += len(paths)
        weight = (scale // den) << bits
        j = owner[seq]
        for position,p in enumerate(paths):
            value = weight + (1 << (offset-position-1))
            records = by_path.setdefault(p,{})
            records[j] = records.get(j,0) + value
            totals[p] = totals.get(p,0) + value
    leader = max(totals,key=totals.get)
    support = by_path[leader]
    answers = {}
    for rival, other in by_path.items():
        if rival == leader:
            continue
        # A group without leader support cannot help a rival when withdrawn.
        gains = [(v-other.get(j,0),j) for j,v in support.items() if j >= 0 and v>other.get(j,0)]
        answers[rival] = first_crossing(totals[rival]-totals[leader],gains)
    return leader, answers


def margins(case):
    events, _, _ = case
    owner, scale = layout(*case)
    rows = {}
    totals = {}
    stride = 1+max(len(paths) for _,paths in events)
    for seq,(den,paths) in enumerate(events):
        group = owner[seq]
        for pos,p in enumerate(paths):
            tag = (seq+1)*stride-pos
            values = rows.setdefault(p,{})
            values[group] = (values.get(group,(0,0))[0]+scale//den,tag)
            totals[p] = (totals.get(p,(0,0))[0]+scale//den,tag)
    leader = max(totals,key=totals.get)
    out = {}
    original = rows[leader]
    for p,rival in rows.items():
        if p == leader:
            continue
        pairs = {}
        for j in original.keys() | rival.keys():
            rv,rt = rival.get(j,(0,0))
            lv,lt = original.get(j,(0,0))
            pairs[j] = (rv-lv,rt,lt)
        out[p] = pairs
    return leader,out


def pair(case):
    leader, rows = margins(case)
    answers = {}
    for rival, values in rows.items():
        order = sorted(values,key=lambda j:max(values[j][1:]))
        digits = {}
        for ix, j in enumerate(order):
            delta, rt, lt = values[j]
            digits[j] = (delta << len(order)) + ((1 if rt>lt else -1) << ix)
        answers[rival] = solve_signed(digits)
    return leader,answers


def conditional_solution(values, tie="observed"):
    deltas = {j:v[0] for j,v in values.items()}
    start = sum(deltas.values())
    available = [( -x,j) for j,x in deltas.items() if j >= 0 and x < 0]
    best = first_crossing(start,available)
    if tie == "strict" or best == 0:
        return best
    for pinned, (_, rt, _) in values.items():
        if not rt:
            continue
        forced = 0
        if tie == "observed":
            if values.get(-1,(0,0,0))[2] > rt or values[pinned][2] > rt:
                continue
            for j, (_, _, lt) in values.items():
                if j >= 0 and lt > rt:
                    forced |= 1 << j
        if best is not None and forced.bit_count() >= best.bit_count():
            continue
        base = start - sum(deltas[j] for j in deltas if j>=0 and forced & (1<<j))
        costs = [(gain,j) for gain,j in available if j!=pinned and not forced & (1<<j)]
        witness = first_crossing(base,costs,strict=False,initial=forced)
        if witness is not None and (best is None or witness.bit_count()<best.bit_count()):
            best = witness
    return best


def conditional(case):
    leader, rows = margins(case)
    return leader,{p:conditional_solution(row) for p,row in rows.items()}


def distances(answer):
    return {p: None if m is None else m.bit_count() for p,m in answer[1].items()}


PLANS = {"Packed":packed, "Pair":pair, "Conditional":conditional, "Worlds":worlds}
