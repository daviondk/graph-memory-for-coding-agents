"""Reusable exact top-k scores under confirmed unit co-change inserts."""
from collections import Counter
from heapq import nlargest
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"frontier"))
from frontier_rpc import encode, decode, frame, vint, Cursor, best
from lazy_reader import Cache, POST

K = 8
METHODS = ("invalidate", "known", "scalar", "per_partner", "full_map")


def score_map(payload):
    return decode(frame(b"\0"+payload))[0]


def record(method, scores, base, extra):
    body = encode(scores)
    if method in ("invalidate", "full_map"):
        return body
    if method in ("per_partner","lexicographic"):
        # One byte still charged for an empty counter map.
        return vint(base) + vint(len(body)) + body + encode(extra)
    return vint(base) + body


def parse(method, data):
    if method in ("invalidate", "full_map"):
        return score_map(data), 0, {}
    cur = Cursor(data)
    base = cur.number()
    if method in ("per_partner","lexicographic"):
        scores = score_map(cur.blob())
        return scores, base, score_map(data[cur.at:])
    return score_map(data[cur.at:]), base, {}


class Client:
    def __init__(self, cap, method):
        self.cache = Cache(cap)
        self.method = method
        self.work = Counter()

    def put(self, f, scores, base, extra, refresh):
        data = record(self.method, scores, base, extra)
        self.cache.put((POST, f), data, refresh=refresh)
        self.work["bytes_encoded"] += len(data)

    def update(self, files):
        for f in files:
            key = (POST,f)
            data = self.cache.items.get(key)
            if data is None:
                continue
            if self.method == "invalidate":
                self.cache.drop(key)
                self.work["invalidated"] += 1
                continue
            scores, base, extra = parse(self.method, data)
            self.work["bytes_decoded_on_write"] += len(data)
            unknown = []
            for other in files:
                if other == f:
                    continue
                if other in scores or base == 0:
                    scores[other] = scores.get(other, 0) + 1
                else:
                    unknown.append(other)
            if unknown and self.method == "known":
                self.cache.drop(key)
                self.work["invalidated"] += 1
                continue
            if unknown and self.method == "scalar":
                base += 1
            if self.method in ("per_partner","lexicographic"):
                for other in unknown:
                    extra[other] = extra.get(other, 0) + 1
            self.put(f, scores, base, extra, refresh=False)

    def query(self, f, tie, prior, remote):
        data = self.cache.get((POST,f))
        reason = "absent"
        if data is not None:
            scores, base, extra = parse(self.method, data)
            bound = base + max(extra.values(), default=0)
            cutoff = nlargest(K, scores.values())[-1] if len(scores) >= K else 0
            if not bound or cutoff > bound:
                return best(scores,f,tie,prior), "local", b"", b""
            if self.method == "lexicographic" and cutoff == bound and cutoff > base:
                ranked = best(scores,f,tie,prior)
                last = ranked[-1][0]
                rivals = (i for i,n in extra.items() if base + n == cutoff)
                if all((tie[i], -i) < (tie[last], -last) for i in rivals):
                    return ranked, "local_tie", b"", b""
            reason = "bound"
        rank, req, reply, _ = remote(f,tie,prior)
        scores, _ = decode(reply)
        base = 0 if self.method == "full_map" or len(scores) < K else min(scores.values()) - 1
        self.put(f,scores,base,{},refresh=True)
        return rank, reason, req, reply
