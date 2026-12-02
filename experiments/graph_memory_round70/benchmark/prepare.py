"""Read historical edits and label-free target queries, project only matched document frequencies."""
from __future__ import annotations

import ast
import csv
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

import polars as pl
from common import ARCHIVE, DATA, EXP, FIELDS, HERE, SWE, TIME, read, save, sha

ID = re.compile(r"[A-Za-z_][A-Za-z_0-9]{2,}")
MASK = re.compile(r"https?://\S+|\b[\w.-]+__[\w.-]+-\d+\b|\B#\d+\b|\b[0-9a-f]{32,64}\b|\b(?:PR|issue|pull[ -]request|ticket|GH|bug|changeset)\s*[-:#]?\s*\d{2,}\b|\b(?:pulls?|issues?|tickets?)/\d+\b|\b(?:commit|revision|changeset)\s+[0-9a-f]{7,40}\b", re.I)


def pattern(filename, var):
    expr = next(n.value.args[0] for n in ast.parse(filename.read_bytes()).body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == var)
    return re.compile(ast.literal_eval(expr), re.I)


BAD = pattern(EXP / "graph_memory_round3/real_swe/acquire.py", "BAD")
EXTRA = pattern(EXP / "graph_memory_round64/trace_read/extract.py", "EXTRA")
PINS = {}


def pinned(path, expected=None):
    raw = path.read_bytes()
    key = path.as_posix().replace(ARCHIVE.as_posix() + "/", "archive/").replace(DATA.as_posix() + "/", "data/").replace(EXP.as_posix() + "/", "experiments/")
    PINS[key] = sha(raw)
    if expected is not None:
        assert PINS[key] == expected, key
    return raw


def hashes_csv(path):
    return list(csv.DictReader(pinned(path).decode("utf-8-sig").splitlines()))


def terms(text):
    return set(t.lower() for t in ID.findall(text or ""))


def safe(text):
    return not (BAD.search(text) or EXTRA.search(text))


def project(path_deltas, episode):
    record = {field: set() for field in FIELDS}
    for path, counts in path_deltas.items():
        for term, balance in counts.items():
            record["unsigned"].add(term)
            if balance:
                record["positive" if balance > 0 else "negative"].add(term)
                bit = int(sha(f"r70|{episode}|{path}|{term}".encode())[:2], 16) & 1
                if (balance > 0) != bool(bit):
                    record["placebo"].add(term)
    return record


def change(count, left, right):
    count.update(right - left)
    count.subtract(left - right)


def trace(raw, episode, stats):
    actions, responses = defaultdict(list), defaultdict(list)
    for i, line in enumerate(raw.splitlines()):
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            stats["malformed_lines"] += 1
            continue
        if row.get("isSidechain"):
            continue
        content = (row.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if row.get("type") == "assistant" and b.get("type") == "tool_use":
                actions[b.get("id")].append((i, b.get("name"), b.get("input") or {}))
            if row.get("type") == "user" and b.get("type") == "tool_result":
                responses[b.get("tool_use_id")].append((i, bool(b.get("is_error"))))
    deltas = defaultdict(Counter)
    for tid, items in actions.items():
        if len(items) != 1 or items[0][1] not in ("Edit", "MultiEdit"):
            continue
        i, name, args = items[0]
        stats["candidate_edits"] += 1
        receipts = responses[tid]
        if not tid or len(receipts) != 1 or receipts[0][0] <= i or receipts[0][1]:
            stats["unconfirmed"] += 1
            continue
        parts = PurePosixPath(str(args.get("file_path", "")).replace("\\", "/")).parts
        if "testbed" not in parts or ".." in parts:
            stats["outside"] += 1
            continue
        path = "/".join(parts[parts.index("testbed") + 1:])
        if not path:
            continue
        stats["confirmed_edits"] += 1
        for unit in args.get("edits", [args]):
            if isinstance(unit.get("old_string"), str) and isinstance(unit.get("new_string"), str):
                change(deltas[path], terms(unit["old_string"]), terms(unit["new_string"]))
                stats["replacement_units"] += 1
    return project(deltas, episode)


def patch_record(text, episode):
    deltas = defaultdict(Counter)
    path, active, added, removed = None, False, set(), set()
    for line in (text or "").splitlines() + ["diff --git a/. b/."]:
        if line.startswith(("diff --git ", "@@")):
            if active and path is not None:
                change(deltas[path], removed, added)
            added, removed = set(), set()
            active = line.startswith("@@")
            if not active:
                match = re.search(r' b/(.+?)"?$', line)
                path = match[1] if match else None
        elif active and line.startswith("-"):
            removed.update(terms(line[1:]))
        elif active and line.startswith("+"):
            added.update(terms(line[1:]))
    return project(deltas, episode)


def screen_stats(records):
    return {k: {"tokens": sum(len(r[k]) for r in records.values()),
                 "episodes": sum(bool(r[k]) for r in records.values())} for k in FIELDS}


def project_query(candidates, store, query, k, allowed=True):
    df = Counter(t for c in candidates for t in store[c]["unsigned"] & query) if allowed else {}
    n = len(candidates)
    cutoff = max(1, n / 10)
    scores = {}
    for c in candidates[:k]:
        scores[c] = {field: sorted(df[t] for t in query & store[c][field] if 0 < df.get(t, 0) <= cutoff) for field in FIELDS}
    return scores


def main():
    old_ranks_path = EXP / "graph_memory_round60/benchmark/inputs.json.gz"
    pinned(old_ranks_path)
    old = read(old_ranks_path)[:99]
    library = {x["trace_key"]: x["instance_id"] for x in hashes_csv(SWE / "evaluation_library.csv")}
    inputs = EXP / "graph_memory_round64/trace_read"
    raw_sequence = pinned(inputs / "sequences.json.gz", read(inputs / "inputs.json")["episodes_sha256"])
    histories = {x["session"]: x for x in json.loads(gzip.decompress(raw_sequence))}
    stats = Counter()
    lite = {}
    for key in sorted(library):
        source = histories[sha(("trace-v1/" + key).encode())[:16]]
        if source.get("excluded"):
            stats["filtered_source"] += 1
            lite[key] = project({}, key)
        else:
            raw = (DATA / "traces" / (key + ".jsonl")).read_bytes()
            assert sha(raw) == source["sha256"]
            lite[key] = trace(raw, key, stats)
    lite_candidates = sorted(lite)
    statements = {}
    tables = ["SWEContextBench_Related_Lite", "SWEContextBench_Related"]
    for table in tables:
        p = DATA / (table + ".parquet")
        pinned(p)
        for t in pl.read_parquet(p, columns=["instance_id", "repo", "problem_statement"]).iter_rows(named=True):
            statements.setdefault(t["instance_id"], t)
    clipped = json.loads(pinned(SWE / "queries.json"))
    opens = {r["target"]: r["cutoff_utc"] for r in hashes_csv(TIME / "query_times_lite.csv")}
    merged = {r["trace_key"]: r["source_merge"] for r in hashes_csv(TIME / "source_times_lite.csv")}
    results = []
    for i, row in enumerate(old):
        target = row["task"]
        assert row["repo"] == statements[target]["repo"] and clipped[i]["ordinal"] == i
        allowed = safe(statements[target]["problem_statement"])
        ranked = row["ranks"]["fusion"]
        assert set(ranked) <= set(lite_candidates) and len(ranked) == len(set(ranked)) == 10
        reader = row["readers"]["full"][0]
        assert reader in ranked[:5]
        ordered = ranked + [c for c in lite_candidates if c not in ranked]
        q = terms(MASK.sub(" ", clipped[i]["query"]))
        comparators = {m: row["ranks"][m] for m in ("bm25_flat", "bm25_outcome", "sparse_fields", "dense_flat", "recall_hybrid")}
        results.append(dict(target=target, repo=row["repo"], panel="lite", pool=300, allowed=allowed, baseline=ranked,
                            reader=reader, scores=project_query(ordered, lite, q, 10, allowed), comparators=comparators,
                            earlier={c: bool(merged.get(c) and opens.get(target) and merged[c] < opens[target]) for c in ranked}))
    transfer = DATA / "full-transfer/SWEContextBench_Experience.parquet"
    pinned(transfer)
    source_rows = {r["instance_id"]: r for r in pl.read_parquet(transfer, columns=["instance_id","problem_statement","patch"]).iter_rows(named=True)}
    full, full_stats = {}, Counter()
    for key, row in source_rows.items():
        if safe(row["problem_statement"]):
            full[key] = patch_record(row["patch"], key)
        else:
            full_stats["filtered_source"] += 1
            full[key] = project({}, key)
    ref = EXP / "memory_next/transfer/blind_freeze.json"
    frozen = TIME / "blind_ranks.jsonl.gz"
    lines = gzip.decompress(pinned(frozen, read(ref)["sha256"][frozen.name])).splitlines()
    for line in lines:
        row = json.loads(line)
        if row["scope"] != "repo_time":
            continue
        target = row["target"]
        orig = statements[target]
        candidates = row["ranks"]["separate"]
        assert target not in candidates and len(set(candidates)) == len(candidates) == row["candidates"]
        description = orig["problem_statement"]
        allowed = safe(description)
        query = terms(" ".join(MASK.sub(" ", description).split()[:280]))
        results.append(dict(target=target, repo=orig["repo"], panel="earlier_prs", pool=len(candidates),
                            allowed=allowed, baseline=candidates[:10], scores=project_query(candidates, full, query, 10, allowed),
                            comparators={s: row["ranks"][s][:10] for s in ("issue256", "card", "recency")}))
    assert len({r["target"] for r in results}) == len(results) == 357
    save(HERE / "overlaps.json.gz", results)
    save(HERE / "source.json", dict(sha256=PINS, lite_trace_set=read(inputs/"inputs.json")["episodes_sha256"],
                                    lite_stats=dict(stats), extension_stats=dict(full_stats), fields_lite=screen_stats(lite),
                                    fields_extension=screen_stats(full), lite_documents=len(lite), extended_documents=len(full)))


if __name__ == "__main__":
    main()
