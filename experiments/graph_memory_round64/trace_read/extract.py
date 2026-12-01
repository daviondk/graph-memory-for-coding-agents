"""Build repository-subtree Read episodes. Only the local extraction step needs PyArrow."""
import argparse
import ast
import csv
import gzip
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
GIT_REV = "12ad6ab14e18e9378e1e293c9edbc3f7ce43d27b"
HF_REV = "12c65bd15e2559bc808065565e941ee7bbbd008f"
HF_FILE = "SWEContextBench_Lite_Experience.parquet"
HF_SHA = "7a21f37b8bc179c7db5beeb14e88ac538ba283455c776e6b2535bbfb6e3551b4"
EXTRA = re.compile(r"\b(?:security|denial[- ]of[- ]service|injection attack|arbitrary file (?:read|write)|authorization bypass|cryptographic attack)\b", re.I)
LINES = re.compile(r"(?m)^[ \t]*\d+(?:\t|[ \t]*→)")
ID = re.compile(r"(?m)^\s*instance_id:\s*(\S+)")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_gz(name, data):
    blob = json.dumps(data, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()
    (HERE / name).write_bytes(gzip.compress(blob, compresslevel=9, mtime=0))


def checkout(path):
    if not isinstance(path, str):
        return None
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if "testbed" not in parts or ".." in parts:
        return None
    relative = parts[parts.index("testbed") + 1:]
    return "/".join(relative) or None


def file_text(value):
    if isinstance(value, list):
        value = "\n".join(z.get("text", "") for z in value if isinstance(z, dict) and z.get("type") == "text")
    return isinstance(value, str) and LINES.search(value) is not None


def episodes(raw, expected_id):
    counts = Counter()
    groups, results, targets = {}, defaultdict(list), []
    calls = Counter()
    verified_id = False
    for i, line in enumerate(raw.splitlines()):
        try:
            row = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError):
            targets.append((i, i, "boundary", None))
            counts["malformed_line"] += 1
            continue
        if row.get("isSidechain"):
            counts["sidechain_rows"] += 1
            continue
        msg = row.get("message") or {}
        blocks = msg.get("content")
        if isinstance(blocks, str) and row.get("type") == "user" and "problem_statement:" in blocks and not verified_id:
            found = ID.search(blocks)
            assert found and found[1] == expected_id
            verified_id = True
        if not isinstance(blocks, list):
            continue
        for z in blocks:
            if not isinstance(z, dict):
                continue
            if row.get("type") == "assistant" and z.get("type") == "tool_use":
                mid = msg.get("id")
                group = groups.setdefault(mid or f"anonymous:{i}", [])
                tid = z.get("id")
                path = checkout((z.get("input") or {}).get("file_path")) if z.get("name") == "Read" else None
                if z.get("name") == "Read":
                    counts["read_calls"] += 1
                    counts["inside_calls" if path else "outside_calls"] += 1
                group.append((i, tid, path, bool(mid)))
                calls[tid] += 1
            if row.get("type") == "user" and z.get("type") == "tool_result":
                tid = z.get("tool_use_id")
                results[tid].append((i, bool(z.get("is_error")), file_text(z.get("content"))))
    assert verified_id
    intervals = []
    end_of_session = i + 1
    for group in groups.values():
        hits = [c for c in group if c[2] is not None]
        valid = True
        end = group[-1][0]
        for i, tid, _, has_mid in group:
            receipts = results.get(tid, [])
            if tid and calls[tid] == 1 and len(receipts) == 1 and receipts[0][0] > i and has_mid:
                end = max(end, receipts[0][0])
            else:
                valid = False
                end = end_of_session
        status, path = "other", None
        if hits:
            counts["inside_groups"] += 1
            if len(group) > 1:
                status = "boundary"
                counts["batch_groups"] += 1
                counts["batch_read_calls"] += len(hits)
            elif not valid:
                status = "boundary"
                counts["ambiguous_singletons"] += 1
            else:
                _, tid, path, _ = hits[0]
                _, error, numbered = results[tid][0]
                if error:
                    counts["single_error"] += 1
                elif not numbered:
                    counts["single_no_numbered_text"] += 1
                else:
                    status = "read"
                    counts["single_confirmed"] += 1
        intervals.append((group[0][0], end, status, path, bool(hits)))
    intervals.sort(key=lambda t: t[0])
    clusters = []
    for item in intervals:
        if not clusters or item[0] > clusters[-1][0]:
            clusters.append([item[1], [item]])
        else:
            clusters[-1][0] = max(clusters[-1][0], item[1])
            clusters[-1][1].append(item)
    for end, cluster in clusters:
        if len(cluster) > 1 and any(z[4] for z in cluster):
            counts["overlap_clusters"] += 1
            counts["single_confirmed_in_overlap"] += sum(z[2] == "read" for z in cluster)
            targets.append((cluster[0][0], end, "boundary", None))
        elif len(cluster) == 1 and cluster[0][2] in ("read", "boundary"):
            targets.append(cluster[0][:4])
    ids, segments, run = {}, [], []
    for _, _, kind, path in sorted(targets, key=lambda x:x[0]):
        if kind == "boundary":
            counts["boundaries"] += 1
            if run:
                segments.append(run)
                run = []
            continue
        counts["retained_reads"] += 1
        ix = ids.setdefault(path, len(ids))
        if not run or run[-1] != ix:
            run.append(ix)
        else:
            counts["consecutive_duplicate"] += 1
    if run:
        segments.append(run)
    counts["nonempty_episodes"] = len(segments)
    counts["collapsed_reads"] = sum(len(seg) for seg in segments)
    return segments, counts


def main():
    import pyarrow.parquet as pq
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("D:/CodexResearch/x20-swe-context"))
    parser.add_argument("--old-manifest-dir", type=Path, default=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context"))
    args = parser.parse_args()
    prior = HERE.parents[1] / "graph_memory_round3/real_swe/acquire.py"
    tree = ast.parse(prior.read_bytes())
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "BAD")
    screen = re.compile(ast.literal_eval(node.value.args[0]), re.I)
    manifest_blob = (args.old_manifest_dir / "source.json").read_bytes()
    manifest = json.loads(manifest_blob)
    assert (manifest["github"], manifest["hf"]) == (GIT_REV, HF_REV)
    sources = {Path(r["relative"]).stem:r for r in manifest["files"] if r["relative"].startswith("traces/")}
    fmap = {x.stem: x for x in (args.source / "traces").glob("*.jsonl")}
    map_blob = (args.old_manifest_dir / "evaluation_library.csv").read_bytes()
    imap = {r["trace_key"]: r["instance_id"] for r in csv.DictReader(map_blob.decode("utf8").splitlines())}
    p = args.source / HF_FILE
    assert sha(p.read_bytes()) == HF_SHA
    meta = {r["instance_id"]:r for r in pq.read_table(p, columns=["instance_id", "repo", "problem_statement"]).to_pylist()}
    assert len(meta) == 300 and fmap.keys() == sources.keys() == imap.keys() and set(imap.values()) == meta.keys()
    rows, totals = [], Counter()
    for key in sorted(fmap):
        instance = imap[key]
        m = meta[instance]
        raw = fmap[key].read_bytes()
        s = sha(raw)
        assert s == sources[key]["sha256"]
        repo = sha(("repo-v1/" + m["repo"]).encode())[:16]
        sid = sha(("trace-v1/" + key).encode())[:16]
        if screen.search(m["problem_statement"]) or EXTRA.search(m["problem_statement"]):
            rows.append(dict(session=sid, repo=repo, sha256=s, excluded=True))
            totals["excluded_sessions"] += 1
            continue
        segments, counts = episodes(raw, instance)
        totals.update(counts)
        rows.append(dict(session=sid, repo=repo, sha256=s, episodes=segments, counts=dict(counts)))
    assert len({row["session"] for row in rows}) == len(rows)
    write_gz("sequences.json.gz", rows)
    manifest = dict(github_revision=GIT_REV, hf_revision=HF_REV, experience_sha256=HF_SHA,
                    old_manifest_sha256=sha(manifest_blob), mapping_sha256=sha(map_blob), traces=len(rows),
                    repositories=len({r["repo"] for r in rows}), counts=dict(totals), episodes_sha256=sha((HERE / "sequences.json.gz").read_bytes()))
    (HERE / "inputs.json").write_text(json.dumps(manifest, indent=2, sort_keys=True)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
