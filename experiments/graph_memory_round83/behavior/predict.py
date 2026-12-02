"""Create one fixed-budget recommendation from records visible before the tool block."""
import argparse
from collections import Counter, defaultdict, deque
from fractions import Fraction
from hashlib import sha256
import struct

from prepare_behavior import HERE, OLD, get, put, require

ARMS = ("OverlapSuffix", "Window8", "Window4", "FreshGate", "LastError", "MRU", "LastQuery", "FreqRec")
Q = struct.Struct("<IB20Q")
R = struct.Struct("<IQQ")
WIRE = 8 * (Q.size + R.size)
require(WIRE == 1480, "wire format")


def encode(queries, reads):
    wire = bytearray(WIRE)
    for i, (end, ids) in enumerate(queries):
        require(0 < len(ids) <= 20 and all(ids) and len(ids) == len(set(ids)), "query width / addresses")
        Q.pack_into(wire, Q.size*i, end, len(ids), *ids, *([0]*(20-len(ids))))
    for i, read in enumerate(reads):
        R.pack_into(wire, Q.size*8 + R.size*i, *read)
    return wire


def decode(wire):
    require(len(wire) == WIRE, "wire length")
    queries, reads = [], []
    for end, width, *ids in Q.iter_unpack(wire[:8*Q.size]):
        if width:
            queries.append((end, ids[:width]))
    for end, code, prior in R.iter_unpack(wire[8*Q.size:]):
        if code:
            reads.append((end, code, prior))
    return queries, reads


def vote(rows):
    scores, latest = defaultdict(Fraction), {}
    for end, ids in reversed(rows):
        mass = Fraction(1, len(ids))
        for pos, code in enumerate(ids):
            scores[code] += mass
            latest[code] = (end, -pos)
    return max(scores, key=lambda x:(scores[x], latest[x]))


def propose(wire):
    queries, reads = decode(wire)
    order = list(dict.fromkeys([x for _, ids in queries for x in ids] + [x for _,x,_ in reads]))
    head = queries[0][1][0] if queries else 0
    latest = reads[0][1] if reads else 0
    last_head = reads[0][2] if reads else 0
    fresh = bool(queries and (not reads or queries[0][0] > reads[0][0]))
    span = min(1,len(queries))
    while span < len(queries) and not set(queries[span-1][1]).isdisjoint(queries[span][1]):
        span += 1
    counts, recency = Counter(), {}
    for end, ids in queries:
        for pos, x in enumerate(ids):
            counts[x] += 1
            recency[x] = max(recency.get(x,(-1,0)), (end,-pos))
    for end, x, _ in reads:
        counts[x] += 1
        recency[x] = max(recency.get(x,(-1,0)), (end,0))
    freq = max(counts, key=lambda x:(counts[x],recency[x])) if counts else 0
    heads = [vote(queries[:n]) if fresh else latest for n in (span, len(queries), min(4,len(queries)))]
    heads.extend((head if fresh else latest, latest if last_head and last_head != latest else head,
                  latest, head, freq))
    fallback = order[0] if order else 0
    return order, [h or fallback for h in heads], [len(queries),len(reads),span,int(fresh)]


def rankings(order, heads):
    return [([head] + [x for x in order if x != head])[:3] if head else [] for head in heads]


def validate(queries, reads, result):
    """Direct candidate-wise scoring independently checks every first choice."""
    order, observed, info = result
    q, r = list(queries), list(reads)
    want = list(dict.fromkeys([x for _,ids in q for x in ids] + [x for _,x,_ in r]))
    require(want == order, "candidate order")
    span = next((i for i in range(1,len(q)) if not (set(q[i][1]) & set(q[i-1][1]))),len(q))
    fresh = bool(q and (not r or q[0][0] > r[0][0]))
    require(info == [len(q),len(r),span,int(fresh)], "active suffix and searches")
    if not order:
        require(not any(observed), "empty snapshot")
        return
    first = q[0][1][0] if q else order[0]
    mru = r[0][1] if r else order[0]
    expected = []
    def candidate_key(code, qs, rs, fractional):
        mentions = [(end, -ids.index(code), Fraction(1,len(ids)) if fractional else 1)
                    for end,ids in qs if code in ids]
        mentions += [(end,0,1) for end,target,_ in rs if target == code]
        return sum(m[2] for m in mentions), max((m[:2] for m in mentions), default=(-1,0))
    for n in (span,8,4):
        expected.append(max(order, key=lambda x:candidate_key(x,q[:n],[],True)) if fresh else mru)
    expected.extend((first if fresh else mru, mru if r and r[0][2] not in (0,mru) else first,
                     mru, first, max(order,key=lambda x:candidate_key(x,q,r,False))))
    require(observed == expected, "independent rule ranking")
    for ranked in rankings(order,observed):
        require(len(ranked) == len(set(ranked)) == min(3,len(order)) and set(ranked)<=set(order),
                "matched output slots")


def session(blocks, check=False):
    queries, reads = deque(maxlen=8), deque(maxlen=8)
    known, history_q, history_r = {}, [], []
    out = []
    for cut, starts, receipts in blocks:
        if check:
            prior_q = sorted((x for x in history_q if x[0]<cut), reverse=True)[:8]
            prior_r = sorted((x for x in history_r if x[0]<cut), reverse=True)[:8]
            require(list(queries)==prior_q and list(reads)==prior_r, "strict block prefix")
        latest_head = queries[0][1][0] if queries else 0
        if starts:
            wire = encode(queries,reads)
            result = propose(wire)
            if check:
                validate(queries,reads,result)
            order, heads, meta = result
            out.append([cut,starts,order[:3],heads,len(order),meta])
            for start in starts:
                require(start>=cut and start not in known, "unique read start")
                known[start] = latest_head
        for end, start, payload in receipts:
            require(end>=cut, "receipt block")
            if start:
                require(start<end and start in known, "completion after call")
                item = (end,payload,known[start])
                reads.appendleft(item)
                if check:
                    history_r.append(item)
            else:
                item = (end,payload)
                queries.appendleft(item)
                if check:
                    history_q.append(item)
    return out


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def forecast(verify):
    inputs = get("inputs.json.gz")
    data = {sid: session(bs,check=True) for sid,bs in sorted(inputs.items())}
    put("forecasts.json.gz",data,verify)
    files = ("PROTOCOL_RU.md","prepare_behavior.py","predict.py","inputs.json.gz","targets.json.gz",
             "roster.json.gz","forecasts.json.gz")
    put("seal.json",dict(files={f:digest(HERE/f) for f in files},
                         r82={f:digest(OLD/f) for f in ("events.json.gz","roster.json.gz","prepare.py")},
                         source_revision="cdae27cdd16673f0c682871ad55d325f24cc7020",
                         methods=ARMS,wire_bytes=WIRE),verify)
    print(len(data), "sessions;", sum(len(row[1]) for bs in data.values() for row in bs),
          "predictions made before reading outcomes")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    forecast(cli.parse_args().verify)
