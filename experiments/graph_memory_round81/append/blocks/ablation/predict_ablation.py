"""Freeze the old-history page order, the single-sort new order and all actual reads."""
import argparse
from fractions import Fraction
from itertools import permutations
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pages import Input, bucket, certified, decode_page, encode, query, top, unpack
from predict import fetch, save, totals, transitions


def directory(header):
    fields = unpack(header)
    caps, sizes = {}, {}
    if header:
        for i in range(4):
            cap, size = Fraction(next(fields), next(fields)), next(fields)
            assert bool(cap) == bool(size)
            if size:
                caps[i], sizes[i] = cap, size
    assert next(fields, None) is None
    return caps, sizes


def priority(live, caps):
    """Threat for possible outsiders, including addresses absent from the live view."""
    selected = set(top(live))
    bounds = caps.copy()
    for path, (value, _) in live.items():
        slot = bucket(path)
        if slot in caps and path not in selected:
            bounds[slot] = max(bounds[slot], value + caps[slot])
    return sorted(caps, key=lambda i: (-bounds[i], i))


def load_page(source, block, live, caps, sizes):
    blob = source.read(block)
    assert len(blob) == sizes[block]
    decoded = decode_page(blob)
    assert all(bucket(p) == block for p in decoded)
    expected_cap = caps.pop(block)
    assert max(key[0] for key in decoded.values()) == expected_cap
    for path, (value, timestamp) in decoded.items():
        current, previous = live.get(path, (0, (-1, 0)))
        live[path] = current + value, max(previous, timestamp)


def encode_order(order):
    if len(order) < 2:
        return b""
    choices = list(permutations(sorted(order)))
    return bytes([choices.index(tuple(order))])


def decode_order(blob, slots):
    slots = sorted(slots)
    if len(slots) < 2:
        assert not blob
        return slots
    assert len(blob) == 1
    return list(list(permutations(slots))[blob[0]])


def plan_at_write(saved, source):
    live = totals(saved)
    caps, sizes = directory(source.header)
    while caps:
        block = priority(live, caps)[0]
        load_page(source, block, live, caps, sizes)
    return encode_order(source.loaded)


def fixed_query(initial, source, order):
    live = initial.copy()
    caps, sizes = directory(source.header)
    assert set(order) == set(caps) and len(order) == len(caps)
    for block in order:
        if certified(live, top(live), caps):
            break
        load_page(source, block, live, caps, sizes)
    return dict(top=top(live), pages=source.loaded, bytes=sum(sizes[i] for i in source.loaded))


def forecasts():
    published = fetch(HERE.parent / "predictions.json.gz")
    out = {}
    for uid, run, task, saved, omitted, _, next_event in transitions():
        header, pages = encode(totals(omitted))
        writer = Input(header, pages)
        sidecar = plan_at_write(saved, writer)
        # The new query enters only after the write-time order has been encoded.
        caps, sizes = directory(header)
        old_order = decode_order(sidecar, caps)
        assert old_order == writer.loaded
        live = totals([*saved, next_event])
        frozen = priority(live, caps)
        selected, accesses, size = query(live, Input(header, pages), "Threat")
        arms = dict(Threat=dict(top=selected, pages=accesses, bytes=size),
                    OfflineOrder=fixed_query(live, Input(header,pages), old_order),
                    FrozenNew=fixed_query(live, Input(header,pages), frozen))
        assert arms["Threat"] == published[uid]["arms"]["Threat"]
        assert arms["Threat"]["pages"][:1] == arms["FrozenNew"]["pages"][:1]
        assert all(bool(a["pages"]) == bool(accesses) for a in arms.values())
        out[uid] = dict(run=run, task=task, header=len(header), sizes=sizes_to_list(sizes),
                        write_order=old_order, frozen_order=frozen, sidecar=sidecar.hex(), arms=arms)
    assert out.keys() == published.keys()
    return out


def sizes_to_list(sizes):
    return [sizes.get(i, 0) for i in range(4)]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    result = forecasts()
    save("blocks/ablation/predictions.json.gz", result, args.verify)
    print(f"{len(result)} frozen query transcripts validated against the published Threat access plan.")
