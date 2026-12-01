"""Measure compact, server-computed top-k batches on the same live SQLite/TCP snapshots."""
import argparse
from collections import Counter, deque
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import tempfile
from unittest.mock import patch

import trial
from codec import OBJECTIVES, Reader, nat, rankings

HERE = Path(__file__).resolve().parent
GROUPS = (1, 3, 15)


def baseline(catalog, prior, anchor):
    return sorted((i for i in catalog if i != anchor), key=lambda i: (-prior[i], i))[:8]


def pack_changes(reference, lists):
    payload = bytearray()
    changed_groups = 0
    for group, target in enumerate(lists):
        different = [i for i, (a, b) in enumerate(zip(reference, target, strict=True)) if a != b]
        if different:
            changed_groups |= 1 << group
            payload.append(sum(1 << i for i in different))
            for i in different:
                file_id = target[i]
                options = [nat(file_id << 1)]
                if file_id in reference:
                    options.append(nat(2 * reference.index(file_id) + 1))
                payload.extend(min(options, key=len))
        reference = target
    return bytes([changed_groups]) + payload


def unpack_changes(payload, reference, count):
    reader = Reader(payload)
    changed = reader.byte()
    assert changed < (1 << count)
    result = []
    for group in range(count):
        updated = reference.copy()
        if changed & (1 << group):
            positions = reader.byte()
            assert 0 < positions < (1 << len(reference))
            for i in range(len(reference)):
                if positions & (1 << i):
                    code = reader.number()
                    updated[i] = reference[code >> 1] if code & 1 else code >> 1
        assert len(set(updated)) == len(updated)
        result.append(updated)
        reference = updated
    reader.done()
    return result


def response(db, req):
    reader = Reader(req[4:])
    assert trial.CODES[reader.byte()] == "delta"
    anchor = reader.number() - 1
    group = reader.byte()
    reader.done()
    catalog = [i for i, in db.execute("SELECT id FROM catalog")]
    prior = Counter(i for b, in db.execute("SELECT body FROM recent") for i in trial.decode(b))
    scores = rankings(trial.get_view(db, anchor), catalog, prior, anchor)
    lists = [[i for i, _ in scores[kind]] for bit, kind in enumerate(OBJECTIVES) if group & (1 << bit)]
    payload = pack_changes(baseline(catalog, prior, anchor), lists)
    return trial.pack(bytes([0]) + payload)


def original_lists(hex_frame, count):
    body = bytes.fromhex(hex_frame)
    reader = Reader(body[5:])
    ranks = [[reader.number() for _ in range(reader.number())] for _ in range(count)]
    reader.done()
    return ranks


def project(stream, old_rows):
    expected = {q["step"]: q for q in old_rows}
    recent = deque(maxlen=32)
    catalog = {}
    out = []
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        path = Path(tmp) / "control.sqlite"
        trial.initial(path)
        with closing(trial.open_connection(path)) as db, trial.endpoint(path) as (exchange, ledger):
            for t, (_, names) in enumerate(stream):
                if t in expected:
                    old = expected[t]
                    anchor = old["anchor"]
                    prior = Counter(i for event in recent for i in event)
                    reference = baseline(catalog.values(), prior, anchor)
                    frames = {}
                    for group in GROUPS:
                        count = group.bit_count()
                        request, reply = exchange("delta", anchor, group)
                        assert unpack_changes(reply[5:], reference, count) == original_lists(old["frames"][str(group)][1], count)
                        frames[str(group)] = [request.hex(), reply.hex()]
                    out.append(dict(step=t, anchor=anchor, reference=reference, frames=frames))
                members = names if len(names) <= 64 else []
                with db:
                    trial.write_event(db, catalog, t, members, "split")
                recent.append([catalog[name] for name in members])
        assert len(old_rows) == len(out)
        all_frames = [frame for query in out for frame in query["frames"].values()]
        assert dict(ledger) == dict(req=sum(len(a)//2 for a,_ in all_frames),
                                    res=sum(len(b)//2 for _,b in all_frames), calls=len(all_frames))
    return out


def summarize(archive, old):
    projects = {}
    total = Counter()
    for key, queries in archive["runs"].items():
        previous = old["runs"][key]["queries"]
        assert len(queries) == len(previous)
        costs = Counter()
        for q, orig in zip(queries, previous, strict=True):
            assert q["step"] == orig["step"] and q["anchor"] == orig["anchor"]
            for group in GROUPS:
                k = str(group)
                a, b = [bytes.fromhex(f) for f in q["frames"][k]]
                assert a == trial.pack(bytes([5]) + nat(q["anchor"]+1) + bytes([group]))
                assert b == trial.pack(b[4:]) and b[4] == 0
                ids = unpack_changes(b[5:], q["reference"], group.bit_count())
                assert ids == original_lists(orig["frames"][k][1], group.bit_count())
                costs["objectives_"+str(group.bit_count())] += len(a)+len(b)
                costs["frames"] += 1
                costs["decoded_lists"] += len(ids)
        projects[key] = dict(costs)
        total.update(costs)
    return dict(total=dict(total), projects=projects)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    protocol = sha256((HERE/"BATCH_CONTROL.md").read_bytes()).hexdigest()
    old = trial.read(HERE/"fresh-frames.json.gz")
    arc = HERE/"delta-frames.json.gz"
    stats = HERE/"delta-results.json"
    if args.verify:
        raw = trial.read(arc)
        assert raw["protocol"] == protocol
        assert summarize(raw, old) == trial.read(stats)
    else:
        streams = trial.read(trial.PATHS["fresh"])
        with patch.object(trial, "CODES", trial.CODES+("delta",)), patch.object(trial, "respond", response):
            runs = {k: project(streams[k.removeprefix("fresh/")], v["queries"]) for k,v in old["runs"].items()}
        raw = dict(protocol=protocol, runs=runs)
        trial.write(arc, raw)
        trial.write(stats, summarize(raw, old))
    print(summarize(raw, old)["total"])


if __name__ == "__main__":
    main()
