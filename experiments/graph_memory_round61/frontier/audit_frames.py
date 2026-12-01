"""Audit actual captured TCP bytes and source work against an independent in-memory graph."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO

from measure import HERE, R60, load, prepare, save


def width(i):
    return max(1, (i.bit_length() + 6) // 7)


def unpack_frame(hex_string):
    frame = bytes.fromhex(hex_string)
    assert int.from_bytes(frame[:4], "big") == len(frame) - 4
    return frame, BytesIO(frame[4:])


def number(stream):
    shift = result = 0
    while True:
        b = stream.read(1)
        assert b and shift < 35
        result += (b[0] % 128) << shift
        if b[0] < 128:
            return result
        shift += 7


def decode_reply(stream):
    assert stream.read(1) == bytes([0])
    h = number(stream)
    output = {}
    if h % 2:
        value = 0
        for _ in range(h >> 1):
            value += 1 + number(stream)
            spec = number(stream)
            if spec % 2:
                start = number(stream)
                packed = stream.read(number(stream))
                bits = int.from_bytes(packed, "little")
                ids = [start + k for k in range(bits.bit_length()) if (bits >> k) % 2]
            else:
                ids = []
                index = -1
                for _ in range(spec >> 1):
                    index += 1 + number(stream)
                    ids.append(index)
            assert len(ids) == spec >> 1 and not (set(ids) & output.keys())
            output.update(dict.fromkeys(ids, value))
    else:
        pos = -1
        for _ in range(h >> 1):
            pos += number(stream) + 1
            output[pos] = number(stream)
    assert not stream.read(1)
    return output


def gap_width(ids):
    return sum(width(v - (ids[j-1] if j else -1) - 1) for j,v in enumerate(ids))


def minimal(source):
    ids = sorted(source)
    raw = width(2 * len(ids)) + gap_width(ids) + sum(width(source[i]) for i in ids)
    groups = sorted(set(source.values()))
    split = width(2 * len(groups)+1)
    for j,value in enumerate(groups):
        split += width(value - (groups[j-1] if j else 0) - 1)
        members = [i for i in ids if source[i] == value]
        sparse = width(2*len(members)) + gap_width(members)
        span = (members[-1]-members[0])//8+1
        bitmap = width(2*len(members)+1) + width(members[0]) + width(span) + span
        split += min(sparse, bitmap)
    return 5+min(raw,split), "flat" if raw<=split else "group"


def audit():
    cases = load(HERE/"frames.json.gz")
    stats = Counter()
    for repo,stream in load(R60/"panel/events.json.gz").items():
        ops,_ = prepare(stream, "B")
        boundary = sum(op[0]=="w" for op in ops)//2
        events = []
        by_file = defaultdict(list)
        row_iter = iter(cases[repo]["rows"])
        tx,rx = sha256(),sha256()
        for op in ops:
            if op[0] == "w":
                _,j,sha,files = op
                assert len(events)==j
                events.append(files)
                for k in files:
                    by_file[k].append(j)
            elif len(events) >= boundary:
                _,anchor,tie,_,rank = op
                row = next(row_iter)
                assert [len(events),anchor] == [row["prefix"],row["anchor"]]
                b,c = unpack_frame(row["request"])
                tx.update(b)
                assert c.read(1)==bytes([4]) and number(c)-1==anchor and not c.read(1)
                b,c = unpack_frame(row["response"])
                rx.update(b)
                values = decode_reply(c)
                posting = by_file.get(anchor,[])
                counts = Counter(k for j in posting for k in events[j] if k!=anchor)
                sorted_scores = sorted(counts.values(), reverse=True)
                cutoff = sorted_scores[7] if len(sorted_scores)>=8 else 1
                frontier = {i:v for i,v in counts.items() if v>=cutoff}
                assert values==frontier and (len(b),row["mode"])==minimal(frontier)
                selected = sorted((i for i in tie if i!=anchor), key=lambda k:(-counts[k],-tie[k],k))[:8]
                assert row["rank"] == [[i,counts[i]] for i in selected] == [list(pair) for pair in rank]
                work = row["sql"]
                assert sum(width(j) for j in posting)==work.get("posting_bytes",0)
                assert sum(width(i) for j in posting for i in events[j])==work.get("body_bytes",0)
                assert work.get("posting_calls",0)==1 and work.get("posting_rows",0)==bool(posting)
                assert work.get("body_calls",0)==(len(posting)+399)//400 and work.get("body_rows",0)==len(posting)
                stats["queries"] += 1
                stats["pairs"] += len(rank)
                stats["positive_candidates_sent"] += len(values)
        assert next(row_iter,None) is None
        assert tx.hexdigest()==cases[repo]["tx"] and rx.hexdigest()==cases[repo]["rx"]
        stats["stream_digests"]+=2
    return dict(stats)


if __name__=="__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true")
    args = ap.parse_args()
    res = audit()
    if args.verify:
        assert res==load(HERE/"audit.json")
    else:
        save(HERE/"audit.json",res)
    print(res)
