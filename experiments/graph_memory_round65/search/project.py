"""Project completed tool results into a bounded address memory. No code is executed."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round64" / "trace_read"
sys.path.insert(0, str(OLD))
from extract import checkout, file_text

PATH_LINE = re.compile(r"^\s*((?:[A-Za-z0-9_@.+\-/]+/)?[A-Za-z0-9_@+\-][A-Za-z0-9_@.+\-]*\.[A-Za-z0-9_+\-]+)(?=\s*$|:)")
SIMPLE = re.compile(r"^\s*(find|rg|grep|ls|git\s+ls-files)(?:\s|$)")
SHELL_META = re.compile(r"[|;&<>$\x60\r\n()]")
RULES = ("recency", "last_list", "singleton", "recent_union", "fractional", "reset", "votes")


def read(path):
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data)


def write(name, value):
    data = (json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n").encode()
    file = HERE / name
    file.write_bytes(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


def hashed(value):
    return sha256(value.encode()).hexdigest()[:20]


def kind(name, arguments):
    if name in ("Grep", "Glob"):
        return name
    cmd = arguments.get("command", "")
    if name == "Bash" and isinstance(cmd, str) and SIMPLE.match(cmd) and not SHELL_META.search(cmd):
        return "Bash"
    return None


def addresses(value):
    if isinstance(value, list):
        value = "\n".join(z.get("text", "") for z in value if isinstance(z, dict) and z.get("type") == "text")
    result = {}
    if isinstance(value, str):
        for line in value.splitlines():
            match = PATH_LINE.match(line)
            if not match:
                continue
            path = match[1]
            if path.startswith("/"):
                path = checkout(path)
            if path and not any(s in ("", "..") for s in path.split("/")):
                path = "/".join(s for s in path.split("/") if s != ".")
                if path:
                    result[path] = None
            if len(result) == 20:
                break
    return list(result)


def episodes_and_search(raw):
    groups, results, occurrences = {}, defaultdict(list), Counter()
    boundaries = []
    counts = Counter()
    for i, line in enumerate(raw.splitlines()):
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            boundaries.append((i, "boundary", None, i))
            continue
        if row.get("isSidechain"):
            continue
        msg = row.get("message") or {}
        blocks = msg.get("content")
        if not isinstance(blocks, list):
            continue
        for z in blocks:
            if not isinstance(z, dict):
                continue
            if row.get("type") == "assistant" and z.get("type") == "tool_use":
                mid, tid = msg.get("id"), z.get("id")
                name, args = z.get("name"), z.get("input") or {}
                path = checkout(args.get("file_path")) if name == "Read" else None
                groups.setdefault(mid or f"anonymous:{i}", []).append((i, tid, path, bool(mid), kind(name, args)))
                occurrences[tid] += 1
            if row.get("type") == "user" and z.get("type") == "tool_result":
                results[z.get("tool_use_id")].append((i, bool(z.get("is_error")), z.get("content")))
    intervals = []
    eof = len(raw.splitlines())
    for calls in groups.values():
        hits = [c for c in calls if c[2] is not None]
        valid, end = True, calls[-1][0]
        for start, tid, path, mid, tool in calls:
            replies = results[tid]
            if tid and occurrences[tid] == 1 and len(replies) == 1 and replies[0][0] > start and mid:
                end = max(end, replies[0][0])
            else:
                end, valid = eof, False
        action, payload = "other", None
        if hits:
            if len(calls) > 1 or not valid:
                action = "boundary"
            elif not replies[0][1] and file_text(replies[0][2]):
                action, payload = "read", calls[0][2]
        elif len(calls) == 1 and valid and tool and not replies[0][1]:
            paths = addresses(replies[0][2])
            counts["eligible_" + tool] += 1
            if paths:
                action, payload = "search", (tool, paths)
        intervals.append((calls[0][0], end, action, payload, bool(hits)))
    clusters = []
    for z in sorted(intervals, key=lambda a: a[0]):
        if not clusters or z[0] > clusters[-1][0]:
            clusters.append([z[1], [z]])
        else:
            clusters[-1][0] = max(clusters[-1][0], z[1])
            clusters[-1][1].append(z)
    events = list(boundaries)
    for end, cluster in clusters:
        if len(cluster) > 1:
            if any(z[4] for z in cluster):
                events.append((cluster[0][0], "boundary", None, end))
            continue
        start, end, action, payload, _ = cluster[0]
        if action != "other":
            events.append((start, action, payload, end))
    episodes, readings, searches = [], [], []
    for start, action, payload, end in sorted(events, key=lambda x:x[0]):
        if action == "boundary":
            if readings:
                episodes.append((readings, searches))
            readings, searches = [], []
        elif action == "read":
            if not readings or readings[-1][1] != payload:
                readings.append((start, payload, end))
        elif action == "search" and readings:
            searches.append((end, *payload))
            counts["visible_" + payload[0]] += 1
    if readings:
        episodes.append((readings, searches))
    return episodes, counts


def rank(row):
    rec = row["recency"]
    current = row["current"]
    def emit(events, method):
        # The denominator of a search result is set before removal of the current file.
        score = Counter()
        for event in reversed(events):
            weight = Fraction(1, len(event["paths"])) if method == "fractional" else 1
            for path in event["paths"]:
                if path != current:
                    score[path] += weight
        # Python's stable sort preserves most-recent-list order for equal votes.
        paths = sorted(score, key=score.__getitem__, reverse=True) if method in ("fractional", "votes") else list(score)
        return list(dict.fromkeys(paths + rec))
    events = row["events"]
    last = events[-1:]
    return dict(recency=rec, last_list=emit(last,"order"), singleton=emit(last if last and len(last[0]["paths"]) == 1 else [],"order"),
                recent_union=emit(events,"order"), fractional=emit(events,"fractional"),
                reset=emit([e for e in events if e["fresh"]],"fractional"), votes=emit(events,"votes"))


def project(source, check):
    old_rows = read(OLD/"sequences.json.gz")
    roster = {r["session"]:r for r in old_rows}
    xs, labels, ranks = {}, {}, {}
    counts = Counter()
    for file in sorted(source.glob("*.jsonl")):
        sid = sha256(("trace-v1/" + file.stem).encode()).hexdigest()[:16]
        old = roster[sid]
        if "episodes" not in old:
            continue
        raw = file.read_bytes()
        assert sha256(raw).hexdigest() == old["sha256"]
        eps, tally = episodes_and_search(raw)
        counts.update(tally)
        ids = {}
        assert [[ids.setdefault(path,len(ids)) for _,path,_ in s] for s,_ in eps] == old["episodes"]
        def anon(path):
            return hashed(sid + "/" + path)
        for i,(reads, searches) in enumerate(eps):
            seen = []
            for t, (current, target) in enumerate(zip(reads, reads[1:])):
                seen.append(anon(current[1]))
                available = [(end,tool,ps) for end,tool,ps in searches if reads[0][2] < end < target[0]]
                rec = [p for p in dict.fromkeys(reversed(seen)) if p != seen[-1]]
                events = [dict(tool=tool,paths=[anon(p) for p in ps],fresh=end>current[2])
                          for end,tool,ps in available[-3:]]
                q = f"{sid}/{i}/{t}"
                row = dict(repo=old["repo"], current=seen[-1],recency=rec,events=events)
                xs[q], labels[q], ranks[q] = row, anon(target[1]), rank(row)
    assert len(xs) == 528
    for name,value in (("actor-inputs.json.gz",xs),("targets.json.gz",labels),("ranks.json.gz",ranks)):
        if check:
            assert read(HERE/name) == value
        else:
            write(name,value)
    seal = dict(counts=dict(counts), source_sessions=len(roster), inputs=len(xs),
                archives={n:sha256((HERE/n).read_bytes()).hexdigest() for n in
                          ("actor-inputs.json.gz","targets.json.gz","ranks.json.gz")})
    if check:
        assert read(HERE/"seal.json")==seal
    else:
        write("seal.json",seal)
    print("Verified",len(xs),"prefixes",dict(counts))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source",type=Path, default=Path("D:/CodexResearch/x20-swe-context/traces"))
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    project(args.source, args.verify)
