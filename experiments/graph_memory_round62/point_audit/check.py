"""Independently replay candidate membership, scores, LRU weights and SQLite reads from Git paths."""
from collections import Counter, OrderedDict, defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PANEL = HERE.parent / "panel"
POINT = HERE.parent / "point_refill"
sys.path.insert(0, str(HERE.parents[1] / "graph_memory_round61/frontier_proof"))
from check_frames import frame, inner_scoremap, varint

SOURCE = "c3d5c3035f95fad2ee084a1a6b5f686e637329c65ef81b9a64e1e1234a9c5937"
PROTOCOL = "669057ed7e2206329532cebdd222877b2e7f41dd9c310427cc9ddee0c33b378f"
POLICIES = ("frontier", "threats", "all_touched", "one_query")


def read(path):
    content = path.read_bytes()
    return json.loads(gzip.decompress(content) if path.suffix == ".gz" else content)


def rank_bytes(value):
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"


class History:
    def __init__(self):
        self.by_name = {}
        self.recent = deque(maxlen=32)
        self.postings = defaultdict(list)
        self.bodies = []
        self.edges = defaultdict(Counter)

    def advance(self, names):
        ids = tuple(self.by_name.setdefault(n, len(self.by_name)) for n in names)
        self.recent.append(ids)
        if len(ids) < 2:
            return ()
        for f in ids:
            self.postings[f].append(len(self.bodies))
            self.edges[f].update(i for i in ids if i != f)
        self.bodies.append(ids)
        return ids

    def sorted_rank(self, anchor, scores, tie):
        eligible = (i for i in range(len(self.by_name)) if i != anchor)
        ordered = sorted(eligible, key=lambda i: (-scores.get(i, 0), -tie[i], i))
        return [(i, scores.get(i, 0)) for i in ordered[:8]]

    def source_work(self, anchor, targets):
        if targets is None:
            ids = self.postings[anchor]
            return Counter(posting_calls=1, posting_rows=int(bool(ids)),
                           posting_bytes=sum(len(varint(j)) for j in ids),
                           body_calls=(len(ids) + 399) // 400, body_rows=len(ids),
                           body_bytes=sum(len(varint(i)) for j in ids for i in self.bodies[j]))
        requested = [anchor, *targets]
        rows = [self.postings[i] for i in requested if self.postings[i]]
        return Counter(point_targets=len(targets), posting_calls=(len(requested)+399)//400,
                       posting_rows=len(rows), posting_bytes=sum(len(varint(j)) for row in rows for j in row))


@dataclass
class Entry:
    # Remember the entire oracle state at the last full refresh to derive increments
    # directly by subtraction. This is free only in the independent offline checker.
    initial: dict
    admitted: set
    bound: int

    def view(self, truth):
        known = dict(truth) if self.bound == 0 else {i: truth[i] for i in self.admitted}
        increments = {i: n-self.initial.get(i, 0) for i, n in truth.items()
                      if i not in known and n > self.initial.get(i, 0)}
        return known, increments


class Shadow:
    def __init__(self, budget, width, policy):
        self.budget = budget
        self.width = width
        self.policy = policy
        self.order = OrderedDict()
        self.sizes = {}
        self.bytes = 0
        self.peak = 0
        self.counts = Counter()
        self.checks = Counter()
        self.tx = sha256()
        self.rx = sha256()

    def charge(self, anchor, record, truth, newest):
        known, changes = record.view(truth)
        scores = inner_scoremap(known)
        body_size = len(varint(record.bound)) + len(varint(len(scores))) + len(scores) + len(inner_scoremap(changes))
        size = 1 + len(varint(anchor+1)) + len(varint(body_size)) + body_size
        self.bytes -= self.sizes.pop(anchor, 0)
        if size > self.budget:
            self.order.pop(anchor, None)
            return
        self.order[anchor] = record
        if newest:
            self.order.move_to_end(anchor)
        self.bytes += size
        self.sizes[anchor] = size
        while self.bytes > self.budget:
            oldest, _ = self.order.popitem(last=False)
            self.bytes -= self.sizes.pop(oldest)
        self.peak = max(self.peak, self.bytes)

    def write(self, graph, ids):
        for i in ids:
            if i in self.order:
                self.charge(i, self.order[i], graph.edges[i], False)

    def inspect(self, graph, anchor, tie, gold, row):
        truth = graph.edges[anchor]
        assert row[:2] == [len(graph.bodies), anchor]
        entry = self.order.get(anchor)
        if entry is None:
            reason = "miss"
        else:
            self.order.move_to_end(anchor)
            known, changes = entry.view(truth)
            rank = graph.sorted_rank(anchor, known, tie)
            weak_id, weak_score = rank[-1] if rank else (None, 0)
            threats = []
            if entry.bound:
                assert len(rank) == 8 and weak_score > entry.bound
                floor = (weak_score, tie[weak_id], -weak_id)
                threats = sorted(i for i, delta in changes.items()
                                 if (entry.bound + delta, tie[i], -i) > floor)
            if not threats:
                assert rank == gold
                reason = "local"
            elif self.policy == "frontier":
                reason = "refill"
            else:
                reason = "point"
        self.counts.update(queries=1)
        self.counts[reason] += 1
        assert row[2] == reason, (row[0], row[2], reason)
        if reason == "local":
            assert row[3:5] == ["", ""] and len(row) == 6 and row[5] == self.bytes
            return
        if reason == "point":
            targets = sorted(changes) if self.policy == "all_touched" else threats
            gaps = (i-p-1 for i, p in zip(targets, [-1]+targets))
            request = frame(5, varint(anchor+1) + varint(len(targets)) + b"".join(varint(g) for g in gaps))
            # A second calculation uses intersections of concrete event IDs.
            positions = set(graph.postings[anchor])
            counts = {i: len(positions.intersection(graph.postings[i])) for i in targets}
            assert all(counts[i] == truth[i] for i in targets)
            reply = frame(0, b"".join(varint(counts[i]) for i in targets))
            assert graph.sorted_rank(anchor, known|counts, tie) == gold
            if self.policy != "one_query":
                entry.admitted.update(targets)
                self.charge(anchor, entry, truth, False)
            cost = graph.source_work(anchor, targets)
            self.checks.update(point_rpcs=1, point_targets=len(targets), competitive_targets=len(threats),
                               touched_targets=len(changes), point_sql_bytes=cost["posting_bytes"],
                               point_sql_rows=cost["posting_rows"], point_sql_calls=cost["posting_calls"],
                               point_request=len(request), point_reply=len(reply))
        else:
            ordered = sorted(truth.values(), reverse=True)
            threshold = ordered[self.width-1] if len(ordered) >= self.width else 1
            limited = {i: n for i, n in truth.items() if n >= threshold}
            new = Entry(dict(truth), set(limited), threshold-1)
            assert graph.sorted_rank(anchor, limited, tie) == gold
            self.charge(anchor, new, truth, True)
            request = frame(4, varint(anchor+1))
            reply = frame(0, inner_scoremap(limited))
            cost = graph.source_work(anchor, None)
            cost.update(positive=len(truth), selected=len(limited), excess=max(0, len(limited)-self.width))
        assert bytes.fromhex(row[3]) == request and bytes.fromhex(row[4]) == reply
        assert row[5] == self.bytes and cost == Counter(row[6])
        self.tx.update(request)
        self.rx.update(reply)
        self.counts.update(request=len(request), reply=len(reply), wire=len(request)+len(reply), calls=1,
                           sql_bytes=cost["posting_bytes"]+cost["body_bytes"],
                           sql_calls=cost["posting_calls"]+cost["body_calls"], targets=cost["point_targets"])


def verify_repo(repo, stream, cases, published):
    shadows = {}
    for cap in (1024, 4096):
        for width in (8, 12):
            for policy in POLICIES:
                prefix = f"new/{cap}/{width}/{policy}"
                shadows[prefix] = Shadow(cap, width, policy)
    graph = History()
    cut = sum(2 <= len(names) <= 64 for _, names in stream)//2
    all_rank = sha256()
    observed = sha256()
    active = 0
    for t, (sha, paths) in enumerate(stream):
        names = paths if len(paths) <= 64 else []
        if t >= 64 and len(names) >= 2:
            anchor = graph.by_name.get(names[int(sha, 16) % len(names)], -1)
            tie = Counter(i for ids in graph.recent for i in ids)
            gold = graph.sorted_rank(anchor, graph.edges[anchor], tie)
            all_rank.update(rank_bytes([sha, anchor, gold]))
            if len(graph.bodies) >= cut:
                observed.update(rank_bytes(gold))
                for prefix, client in shadows.items():
                    row = cases[f"{prefix}/{repo}"]["rows"][active]
                    try:
                        client.inspect(graph, anchor, tie, gold, row)
                    except (AssertionError, KeyError) as error:
                        raise AssertionError((prefix, repo, active, sha)) from error
                active += 1
        ids = graph.advance(names)
        for client in shadows.values():
            client.write(graph, ids)
    out = {}
    for prefix, client in shadows.items():
        case = cases[f"{prefix}/{repo}"]
        assert case["head"] == stream[-1][0] and case["oracle"] == all_rank.hexdigest()
        assert len(case["rows"]) == active and case["rank_sha"] == observed.hexdigest()
        assert client.peak == case["peak"]
        assert (case["tx_sha"], case["rx_sha"]) == (client.tx.hexdigest(), client.rx.hexdigest())
        official = published[prefix]["projects"][repo].copy()
        assert official.pop("peak") == client.peak
        assert client.counts == Counter(official)
        out[prefix] = dict(metrics=dict(client.counts), checks=dict(client.checks))
    return active, out


def main():
    source = PANEL / "events.json.gz"
    wire = POINT / "new-frames.json.gz"
    assert sha256(source.read_bytes()).hexdigest() == SOURCE
    published = read(POINT / "new-results.json")
    archive = read(wire)
    assert archive["sources"] == {"new": SOURCE} and archive["protocol"] == PROTOCOL
    assert sha256((POINT/"PROTOCOL.md").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == PROTOCOL
    total = Counter()
    groups = defaultdict(Counter)
    count_by_repo = {}
    extra = {}
    for repo, stream in read(source).items():
        n, out = verify_repo(repo, stream, archive["cases"], published)
        count_by_repo[repo] = n
        for prefix, block in out.items():
            groups[prefix].update(block["metrics"])
            total.update(block["checks"])
            extra.setdefault(prefix, {})[repo] = block["checks"]
    assert len(archive["cases"]) == sum(len(v) for v in extra.values()) == 96
    assert groups.keys() == published.keys()
    for prefix, metrics in groups.items():
        assert metrics == Counter(published[prefix]["total"])
    totals = sum(groups.values(), Counter())
    result = dict(archive_sha256=sha256(wire.read_bytes()).hexdigest(), panel_sha256=SOURCE,
                  protocol_sha256=PROTOCOL, replays=len(archive["cases"]), independent_queries=count_by_repo,
                  totals=dict(totals), point_checks=dict(total), checks_by_group_and_repo=extra)
    destination = HERE / "audit.json"
    if "--verify" in sys.argv:
        assert read(destination) == result
    else:
        destination.write_text(json.dumps(result, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print("All queries, requests, replies and SQL counters match", result["replays"], dict(totals), dict(total))


if __name__ == "__main__":
    main()
