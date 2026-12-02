"""Condition-independent top-k memory for ordered, uniformly weighted source results."""
from collections import defaultdict
from math import lcm


def compile_memory(events, k):
    membership = defaultdict(int)
    for j, (original_width, files) in enumerate(events):
        assert original_width>0 and original_width>=len(files)==len(set(files))
        for p in files:
            membership[p] |= 1<<j
    groups = {}
    for j, (_,files) in enumerate(events):
        for offset,p in enumerate(files):
            by_event = groups.setdefault(membership[p],{})
            prefix = by_event.setdefault(j,[])
            if len(prefix)<k:
                prefix.append((offset,p))
    widths = [d for d,_ in events]
    unit = lcm(*widths)
    return dict(weights=[unit//d for d in widths], groups=groups, k=k)


def top(memory, active):
    candidates = []
    weights = memory["weights"]
    for signature, by_event in memory["groups"].items():
        included = signature & active
        if not included:
            continue
        latest = included.bit_length()-1
        score = 0
        while included:
            bit = included & -included
            score += weights[bit.bit_length()-1]
            included ^= bit
        for position,p in by_event[latest]:
            candidates.append((-score,-latest,position,p))
    candidates.sort()
    return [p for _,_,_,p in candidates[:memory["k"]]]


def inventory(memory):
    addresses = set()
    occurrences = 0
    source_rows = 0
    for by_event in memory["groups"].values():
        for prefix in by_event.values():
            source_rows += 1
            occurrences += len(prefix)
            addresses.update(p for _,p in prefix)
    return dict(kept_ids=len(addresses),kept_occurrences=occurrences,
                signatures=len(memory["groups"]),signature_source_rows=source_rows)
