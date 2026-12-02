"""Exact top-k RRF over transmitted rank prefixes. All implementations share only catalog IDs."""
from collections import Counter
from hashlib import sha256
from math import lcm
import sqlite3

DEPTH = 20
DENOMINATOR = lcm(*range(61, 61 + DEPTH))
WEIGHT = (0,) + tuple(DENOMINATOR // d for d in range(61, 61 + DEPTH))
METHODS = ("nra", "tail", "mask", "both", "floor")


def order(scores):
    return sorted(scores, key=lambda x: (-scores[x], x))


def exhaustive(lists):
    scores = Counter()
    for listing in lists:
        for i, file in enumerate(listing, 1):
            scores[file] += WEIGHT[i]
    return order(scores)


def server_query(lists, k):
    class SumRanks:
        def __init__(self):
            self.score = 0

        def step(self, rank):
            self.score += WEIGHT[rank]

        def finalize(self):
            return self.score.to_bytes(16, "big")

    with sqlite3.connect(":memory:") as db:
        db.create_aggregate("sum_ranks", 1, SumRanks)
        db.execute("CREATE TABLE postings(source,rank,file,PRIMARY KEY(source,rank)) WITHOUT ROWID")
        db.executemany("INSERT INTO postings VALUES(?,?,?)",
                       ((s, i, f) for s, listing in enumerate(lists) for i, f in enumerate(listing, 1)))
        return [r[0] for r in db.execute("SELECT file,sum_ranks(rank) AS score FROM postings "
                                         "GROUP BY file ORDER BY score DESC, file ASC LIMIT ?", (k,))]


def pack(values, bits):
    value = sum(v << (i * bits) for i, v in enumerate(values))
    return value.to_bytes((len(values) * bits + 7) // 8, "little")


def unpack(packet, count, bits):
    assert len(packet) == (count * bits + 7) // 8
    value = int.from_bytes(packet, "little")
    assert value < 1 << (count * bits)
    return [(value >> (i * bits)) & ((1 << bits) - 1) for i in range(count)]


class Archive:
    def __init__(self, lists):
        self.lists = lists
        self.lengths = [len(row) for row in lists]
        self.mask = Counter()
        first = {}
        for source, row in enumerate(lists):
            assert len(set(row)) == len(row) <= DEPTH
            for pos, f in enumerate(row, 1):
                self.mask[f] |= 1 << source
                first[f] = min(first.get(f, pos), pos)
        self.tail = [max((pos for f, pos in first.items() if self.mask[f].bit_count() >= h), default=0)
                     for h in range(1, len(lists) + 1)]

    def packets(self, method, width):
        uses_count = method in ("count", "count_tail")
        annotate = uses_count or method in ("mask", "both", "floor")
        bits = (len(self.lists)-1).bit_length() if uses_count else len(self.lists)-1
        header = pack(self.tail, 5) if method in ("tail", "both", "floor", "count_tail") else b""
        yield header
        seen = set()
        for d in range(max(self.lengths, default=0)):
            ids = bytearray()
            masks = []
            for s, row in enumerate(self.lists):
                if d >= len(row):
                    continue
                f = row[d]
                ids.extend(f.to_bytes(width, "big"))
                if annotate and f not in seen:
                    # Delete the bit for the first source, which is already known.
                    m = self.mask[f]
                    presence = (m & ((1 << s) - 1)) | ((m >> (s + 1)) << s)
                    masks.append(presence.bit_count() if uses_count else presence)
                seen.add(f)
            yield bytes(ids) + pack(masks, bits)


class Reader:
    def __init__(self, lengths, method, header):
        self.lengths = lengths
        self.method = method
        self.tail = unpack(header, len(lengths), 5) if method in ("tail", "both", "floor", "count_tail") else []
        self.scores = Counter()
        self.seen_in = Counter()
        self.members = {}
        self.support = {}
        self.d = 0
        self.entries = 0

    def advance(self, packet, width):
        self.d += 1
        active = [s for s, n in enumerate(self.lengths) if n >= self.d]
        new = []
        for i, s in enumerate(active):
            f = int.from_bytes(packet[i*width:(i+1)*width], "big")
            if f not in self.scores:
                new.append((f, s))
            assert not (self.seen_in[f] & (1 << s))
            self.seen_in[f] |= 1 << s
            self.scores[f] += WEIGHT[self.d]
        extra = packet[width*len(active):]
        if self.method in ("mask", "both", "floor"):
            for (f, s), m in zip(new, unpack(extra, len(new), len(self.lengths)-1), strict=True):
                self.members[f] = ((m & ((1 << s)-1)) | (1 << s) | ((m >> s) << (s+1)))
        elif self.method in ("count", "count_tail"):
            bits = (len(self.lengths)-1).bit_length()
            for (f, s), count in zip(new, unpack(extra, len(new), bits), strict=True):
                self.support[f] = count+1
        else:
            assert not extra
        self.entries += len(active)

    def certified(self, k):
        remain = [s for s, n in enumerate(self.lengths) if n > self.d]
        if not remain:
            return order(self.scores)[:k]
        if len(self.scores) < k:
            return None
        next_weight = WEIGHT[self.d + 1]
        support = sum(d > self.d for d in self.tail) if self.tail else len(remain)
        unseen_upper = min(len(remain), support) * next_weight
        lows, highs = {}, {}
        for f, score in self.scores.items():
            possibles = [s for s in remain if not (self.seen_in[f] & (1 << s))
                         and (f not in self.members or self.members[f] & (1 << s))]
            lows[f] = score
            if self.method == "floor":
                lows[f] += sum(WEIGHT[self.lengths[s]] for s in possibles)
            future = len(possibles)
            if f in self.support:
                future = self.support[f] - self.seen_in[f].bit_count()
                assert 0 <= future <= len(possibles)
                lows[f] += sum(sorted(WEIGHT[self.lengths[s]] for s in possibles)[:future])
            highs[f] = score + future*next_weight
        ranking = order(lows)
        # Lexicographic IDs decide equality for known contenders. An unknown ID wins a tie conservatively.
        strongest = (unseen_upper, 1)
        for f in reversed(ranking[k:]):
            strongest = max(strongest, (highs[f], -f))
        for f in reversed(ranking[:k]):
            if (lows[f], -f) <= strongest:
                return None
            strongest = max(strongest, (highs[f], -f))
        return ranking[:k]


def replay(archive, method, width, k, states=None):
    packets = archive.packets(method, width)
    header = next(packets)
    reader = Reader(archive.lengths, method, header)
    transcript = bytearray(header)
    for packet in packets:
        reader.advance(packet, width)
        transcript.extend(packet)
        found = reader.certified(k)
        if states is not None:
            states.append((method, tuple(archive.lengths), reader.d, bytes(transcript), found))
        if found is not None and states is None:
            break
    return dict(answer=found, rounds=reader.d, entries=reader.entries, bytes=len(transcript),
                sha256=sha256(transcript).hexdigest())
