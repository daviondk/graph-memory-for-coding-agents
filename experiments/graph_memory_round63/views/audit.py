"""Independent application-frame audit from chronological, hash-pinned Git path streams.

No imports from the server, client, codecs, scoring, or other experiment modules.
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round62"
DIRS = {"A": OLD/"panel", "B": OLD/"confirmation", "C": OLD/"rank_panel", "fresh": HERE.parent/"panel"}
FORMATS = ("row", "column", "pattern")
GROUPS = (1, 2, 4, 8, 3, 15)


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def uint(i):
    assert i >= 0
    count = max(1, (i.bit_length()+6)//7)
    return bytes(((i >> (7*j)) & 127) + (128 if j+1 < count else 0) for j in range(count))


def sequence(ids):
    numbers = sorted(ids)
    assert len(set(numbers)) == len(numbers)
    return uint(len(numbers)) + b"".join(uint(y-x-1) for x,y in zip([-1]+numbers,numbers))


def serialize(slots, fmt):
    """Build the canonical body literally from horizontal incidence, including empty ages."""
    occupied = [j for j,s in enumerate(slots) if s]
    if fmt == "row":
        return bytes([sum(2**j for j in occupied)]) + b"".join(sequence(slots[j]) for j in occupied)
    partners = sorted({f for event in slots for f in event})
    signatures = {f:sum(2**j for j in occupied if f in slots[j]) for f in partners}
    if fmt == "column":
        return sequence(partners) + bytes(signatures.values())
    assert fmt == "pattern"
    groups = sorted(set(signatures.values()))
    return uint(len(groups)) + b"".join(bytes([g])+sequence(f for f in partners if signatures[f]==g)
                                        for g in groups)


def deserialize(data, fmt):
    stream = iter(data)
    def take():
        try:
            return next(stream)
        except StopIteration:
            raise ValueError("truncated binary view") from None
    def value():
        consumed = []
        while True:
            x = take()
            consumed.append(x)
            if x < 128:
                n = sum((b & 127)*128**j for j,b in enumerate(consumed))
                assert bytes(consumed) == uint(n)
                return n
    def ids():
        position = -1
        for _ in range(value()):
            position += 1 + value()
            yield position
    if fmt == "row":
        occupied = take()
        output = [set(ids()) if occupied >> j & 1 else set() for j in range(8)]
    else:
        columns = {}
        if fmt == "column":
            keys = list(ids())
            columns = {f:take() for f in keys}
        else:
            assert fmt == "pattern"
            previous = 0
            for _ in range(value()):
                pattern = take()
                assert previous < pattern
                previous = pattern
                members = list(ids())
                assert members
                for f in members:
                    assert f not in columns
                    columns[f] = pattern
        assert all(columns.values())
        output = [{f for f,bits in columns.items() if bits >> j & 1} for j in range(8)]
    assert next(stream,None) is None
    return output


def weights(slots):
    totals = [defaultdict(Fraction) for _ in range(4)]
    for age,members in enumerate(slots):
        n = len(members)
        for f in members:
            for scores, vote in zip(totals,(1, Fraction(1,2**age), Fraction(1,n), Fraction(1,n*(1+n)))):
                scores[f] += vote
    return totals


def finite():
    cases = 0
    for keys,width in (((16513,),8),((0,129,16513),3)):
        wires = {fmt:set() for fmt in FORMATS}
        dyadic = set()
        for masks in product(range(2**width), repeat=len(keys)):
            rows = [{f for f,m in zip(keys,masks) if m >> j & 1} for j in range(8)]
            key = tuple(weights(rows)[1][f] for f in keys)
            assert key not in dyadic
            dyadic.add(key)
            for fmt in FORMATS:
                body = serialize(rows,fmt)
                assert body not in wires[fmt] and deserialize(body,fmt) == rows
                wires[fmt].add(body)
            cases += 1
        assert all(len(seen)==2**(width*len(keys)) for seen in wires.values())
    return dict(matrices=cases,canonical_round_trips=cases*3,distinct_geometric_vectors=cases,
                domains="8 ages x 1 identified partner and 3 ages x 3 identified partners",
                ids=[0,129,16513])


def frame(body):
    return len(body).to_bytes(4,"big") + body


def inspect(stream, case, proof):
    assert proof["transitions"] == len(stream) and proof["head"] == stream[-1][0]
    assert proof["changed_python_paths"] == sum(len(names) for _,names in stream)
    assert proof["empty_python_transitions"] == sum(not names for _,names in stream)
    assert len(set(s for s,_ in stream)) == len(stream)
    assert all(len(sha)==40 and 0 <= int(sha,16) < 2**160 and names==sorted(set(names)) for sha,names in stream)
    schedule = [i for i,(_,changes) in enumerate(stream) if 2 <= len(changes) <= 64]
    scheduled = [i for i in schedule[len(schedule)//2:] if i>=64]
    assert scheduled==[q["step"] for q in case["queries"]]
    records = {q["step"]:q for q in case["queries"]}
    catalog = {}
    prefix = []
    summary = Counter()
    physical = Counter()
    for step,(sha,paths) in enumerate(stream):
        if step in records:
            q = records[step]
            anchor = catalog.get(paths[int(sha,16)%len(paths)], -1)
            assert q["anchor"] == anchor
            latest = [s - {anchor} for s in reversed(prefix) if anchor in s][:8]
            slots = latest + [set() for _ in range(8-len(latest))]
            prior = Counter(f for s in prefix[-32:] for f in s)
            pool = [f for f in catalog.values() if f!=anchor]
            ranked = [sorted(pool,key=lambda f:(-scores.get(f,0),-prior[f],f))[:8] for scores in weights(slots)]
            bodies = [serialize(slots,fmt) for fmt in FORMATS]
            chosen = min(range(3),key=lambda j:len(bodies[j]))
            frames = q["frames"]
            assert set(frames) == {*FORMATS,"adaptive",*(str(i) for i in GROUPS)}
            sizes = {}
            def check(key, request, response):
                actual_req,actual_res = map(bytes.fromhex,frames[key])
                assert (frame(request),frame(bytes([0])+response)) == (actual_req,actual_res)
                sizes[key] = len(actual_req) + len(actual_res)
                physical.update(req=len(actual_req),res=len(actual_res),calls=1)
            for j,fmt in enumerate(FORMATS):
                check(fmt,bytes([j])+uint(anchor+1),bodies[j])
                assert deserialize(bytes.fromhex(frames[fmt][1])[5:],fmt)==slots
            check("adaptive",bytes([3])+uint(anchor+1), bytes([chosen])+bodies[chosen])
            adaptive = bytes.fromhex(frames["adaptive"][1])
            assert deserialize(adaptive[6:],FORMATS[adaptive[5]]) == slots
            for selection in GROUPS:
                orders = [r for j,r in enumerate(ranked) if selection >> j & 1]
                data = b"".join(uint(len(r))+b"".join(map(uint,r)) for r in orders)
                check(str(selection),bytes([4])+uint(anchor+1)+bytes([selection]),data)
            assert sizes["adaptive"] == min(sizes[fmt] for fmt in FORMATS)+1
            summary.update({m:sizes[m] for m in (*FORMATS,"adaptive")})
            summary.update(queries=1,per_query_min=min(sizes[m] for m in FORMATS))
            summary["chose_"+FORMATS[chosen]] += 1
            for n in (1,2,4):
                summary[f"batch_{n}"] += sizes[str(2**n-1)]
                summary[f"single_{n}"] += sum(sizes[str(2**j)] for j in range(n))
        ids = []
        if len(paths) <= 64:
            for path in paths:
                if path not in catalog:
                    catalog[path] = len(catalog)
                ids.append(catalog[path])
        prefix.append(set(ids))
    assert dict(physical) == case["bytes"]
    return summary,physical


def audit():
    totals = Counter()
    results = {}
    for packet,panels in (("development",("A","B","C")),("fresh",("fresh",))):
        evidence = read(HERE/(packet+"-frames.json.gz"))
        summary = read(HERE/(packet+"-results.json"))
        assert evidence["protocol"] == sha256((HERE/"PROTOCOL.md").read_bytes()).hexdigest()
        observed = set()
        for panel in panels:
            directory = DIRS[panel]
            path = directory/"events.json.gz"
            assert evidence["sources"][panel] == sha256(path.read_bytes()).hexdigest()
            projects,metadata,heads = (read(p) for p in (path,directory/"raw-objects.json",directory/"heads.json"))
            panel_totals = Counter()
            for repo,stream in projects.items():
                key = f"{panel}/{repo}"
                assert heads[repo]["head"] == metadata[repo]["proof"]["head"]
                checks,physical = inspect(stream,evidence["runs"][key],metadata[repo]["proof"])
                assert dict(checks) == summary["projects"][key]
                panel_totals.update(checks)
                totals.update(projects=1,transitions=len(stream),queries=checks["queries"])
                totals.update(physical)
                observed.add(key)
            assert dict(panel_totals) == summary["panels"][panel]
            results[panel] = dict(panel_totals)
        assert observed == set(evidence["runs"]) == set(summary["projects"])
    return dict(checked=dict(totals),panels=results,finite=finite(),status="all exact",
                input="Archived, SHA-256-checked Git path streams; final Git SHA, counts and schedule independently checked against each original object extraction receipt.",
                boundary="Request and reply bytes include 4-byte length, opcode/status and original canonical payload. TCP/IP headers omitted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    result = audit()
    path = HERE/"audit-results.json"
    if args.verify:
        assert read(path)==result
    else:
        path.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(result["checked"],result["finite"])
