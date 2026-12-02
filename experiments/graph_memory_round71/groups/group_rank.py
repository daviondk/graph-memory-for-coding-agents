"""Exact attainable file ranks when every group of observations is enabled or withdrawn jointly."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R70 = HERE.parent.parent / "graph_memory_round70"
sys.path.insert(0, str(R70 / "pinned"))
from rank import ranking


def flags(mask):
    while mask:
        bit = mask & -mask
        yield bit
        mask ^= bit


def subsets(mask):
    value = mask
    while True:
        yield value
        if not value:
            return
        value = (value - 1) & mask


def source_mask(blocks, bitmask):
    return sum(blocks[b.bit_length()-1] for b in flags(bitmask))


def support(events):
    result = {}
    for j, (_, files) in enumerate(events):
        for file in files:
            result[file] = result.get(file, 0) | (1 << j)
    return result


def extrema(events, blocks, required):
    """Output masks are in original event coordinates. Groups may interleave in time."""
    all_sources = (1 << len(events)) - 1
    assert all(blocks) and sum(blocks) == all_sources
    assert sum(mask.bit_count() for mask in blocks) == len(events)
    assert required < (1 << len(blocks))
    fixed = source_mask(blocks, required)
    files = support(events)
    orders = {}
    def place(mask, file):
        if mask not in orders:
            orders[mask] = {p: r for r, p in enumerate(ranking(events, mask, len(files)), 1)}
        return orders[mask][file]

    result = {}
    evaluations = 0
    worst_partial = 0
    for p, mentioned in files.items():
        by_last = [(g, (g & mentioned).bit_length()-1) for g in blocks]
        floor = (fixed & mentioned).bit_length()-1
        best, worst = len(files)+1, 0
        for anchor, j in by_last:
            if j < max(0, floor):
                continue
            base = fixed | anchor
            positive = negative = 0
            partial = []
            for group, last in by_last:
                if group & base or last > j:
                    continue
                if last < 0:
                    negative |= group
                elif group & mentioned == group:
                    positive |= group
                else:
                    partial.append(group)
            worst_partial = max(worst_partial, len(partial))
            for chosen in subsets((1 << len(partial))-1):
                prefix = base | source_mask(partial, chosen)
                favorable, adverse = prefix | positive, prefix | negative
                low, high = place(favorable, p), place(adverse, p)
                evaluations += 2
                if low < best:
                    best, best_at = low, favorable
                if high > worst:
                    worst, worst_at = high, adverse
        result[p] = (best, worst, not bool(fixed & mentioned), best_at, worst_at)
    return result, dict(unique_orders=len(orders), candidate_mask_calls=evaluations,
                        max_partial_free=worst_partial)


def whole_blocks(mask, blocks):
    return all((mask & g) in (0, g) for g in blocks)
