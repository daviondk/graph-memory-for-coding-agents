"""Verify two release objects in memory and emit only de-identified search events."""
from collections import Counter
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import time

import requests

HERE = Path(__file__).resolve().parent
REV = "cdae27cdd16673f0c682871ad55d325f24cc7020"
SOURCE = "https://huggingface.co/datasets/ibragim-bad/swe_rebench_07_2026_trajectories"
OBJECTS = [
    (4110775, "51142febb5e17b2fbac881af5d32ac827c6f25d480769e9ef4bbd397522af994"),
    (4123355, "2995f80247c4b3f96d5344749e7939b4445cd3c8524c72f7e64550084e35cb47"),
]
EXCLUDE = re.compile(r"\b(?:CVEs?|vulnerabilit(?:y|ies)|exploit(?:s|ed|ing|ation)?|injection attack|arbitrary code execution|privilege escalation|authentication bypass|path traversal|cross.site|XSS|CSRF|SSRF|remote code execution|malicious|security advisory)\b", re.I)
FILENAME = re.compile(r"(?:[\w.+@-]+/)*[\w.+@-]+\Z")
SPECIAL = {"README", "LICENSE", "Dockerfile", "Makefile", "CHANGELOG", "NOTICE", "Gemfile", "Rakefile", "Jenkinsfile", "CODEOWNERS", "go.sum", "go.mod"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def anon(kind, value):
    return digest(("swe-rebench-r71/" + kind + "/" + value).encode())[:20]


def save(name, value, verify):
    path = HERE / name
    data = (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    if verify:
        old = path.read_bytes()
        assert data == (gzip.decompress(old) if name.endswith(".gz") else old), name
    else:
        path.write_bytes(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


def fetch(session, run):
    size, expected = OBJECTS[run]
    archive = bytearray()
    for lo in range(0, size, 512 * 1024):
        hi = min(size - 1, lo + 512 * 1024 - 1)
        uri = f"{SOURCE}/resolve/{REV}/trajectories/claude-code/run_{run}.jsonl.gz?range={lo}-{hi}"
        for attempt in range(3):
            try:
                response = session.get(uri, headers={"Range": f"bytes={lo}-{hi}", "Accept-Encoding": "identity"}, timeout=(8, 24), stream=True)
                with response:
                    response.raise_for_status()
                    assert response.status_code == 206
                    assert response.headers["Content-Range"] == f"bytes {lo}-{hi}/{size}"
                    piece = response.raw.read(hi-lo+2)
                    assert len(piece) == hi-lo+1
                break
            except (requests.RequestException, OSError):
                if attempt == 2:
                    raise
                time.sleep(1)
        archive.extend(piece)
    assert digest(archive) == expected
    return gzip.decompress(archive).splitlines()


def parse_paths(event):
    if event.get("truncated") or event.get("omitted_reason") or event.get("completeness") == "partial":
        return "partial", []
    content = event.get("content")
    if not isinstance(content, str) or not content.strip():
        return "empty_or_not_text", []
    if event.get("content_bytes_original", len(content.encode())) != len(content.encode()):
        return "partial", []
    lines = content.strip().splitlines()
    header = re.fullmatch(r"Found (\d+) files?\.?", lines[0].strip(), re.I)
    if header:
        lines.pop(0)
        if int(header[1]) != len(lines):
            return "header_mismatch", []
    if not 1 <= len(lines) <= 20:
        return "outside_size", []
    normalized = []
    for line in lines:
        line = line.strip().replace("\\", "/")
        while line.startswith("./"):
            line = line[2:]
        base = line.rsplit("/", 1)[-1]
        if not FILENAME.fullmatch(line.removeprefix("/")) or any(s in (".", "..") for s in line.split("/")):
            return "not_pure_path_list", []
        if not ("." in base and base not in (".", "..") or base in SPECIAL):
            return "ambiguous_file", []
        normalized.append(line)
    if len(set(normalized)) != len(normalized):
        return "duplicate", []
    return "accepted", normalized


def project(row, run):
    assert row["schema_version"] == "1.1.0" and row["run"]["index"] == run
    assert row["participant"]["scaffold"] == "claude-code" and row["participant"]["model"] == "fable-5"
    instance, repo = row["instance_id"], row["repository"]
    receipt = dict(task=anon("task",instance), project=anon("project",repo or ""), archive_run=run)
    descriptions = " ".join(x["content"] for x in row["prompts"] if x.get("role") == "user" and isinstance(x.get("content"),str)).strip()
    if instance == "ArcadeData__arcadedb-4281":
        return {**receipt,"status":"calibration"}, []
    if not descriptions or not repo:
        return {**receipt,"status":"missing_user_or_repo"}, []
    if EXCLUDE.search(descriptions):
        return {**receipt,"status":"excluded_task"}, []
    counts = Counter()
    lookup, known, events = {}, {}, []
    prior = -1
    for e in row["events"]:
        assert e["seq"] > prior
        prior = e["seq"]
        if e["type"] == "tool_call":
            tool = e.get("tool")
            if tool not in ("Grep","Glob"):
                continue
            if tool == "Grep" and (e.get("input") or {}).get("output_mode", "files_with_matches") != "files_with_matches":
                counts["not_file_mode"] += 1
                continue
            lookup[e["tool_call_id"]] = tool
            counts["file_calls"] += 1
        elif e["type"] == "tool_result" and e.get("tool_call_id") in lookup:
            tool = lookup.pop(e["tool_call_id"])
            if e.get("status") != "success" or e.get("error"):
                counts["unsuccessful"] += 1
                continue
            outcome, paths = parse_paths(e)
            counts[outcome] += 1
            if paths:
                counts["accepted_" + tool] += 1
                ids = [known.setdefault(path, len(known) + 1) for path in paths]
                events.append([e["seq"], len(ids), ids])
    counts["unpaired"] += len(lookup)
    return {**receipt,"status":"included","counts":dict(counts)}, events


def main(verify):
    ledger, bank = {}, {}
    with requests.Session() as session:
        for run in range(2):
            rows = fetch(session, run)
            assert len(rows) == 111
            seen = set()
            for raw in rows:
                row = json.loads(raw)
                sid = anon("trace", row["trajectory_id"])
                assert sid not in ledger
                receipt, events = project(row, run)
                assert receipt["task"] not in seen
                seen.add(receipt["task"])
                ledger[sid] = receipt
                if receipt["status"] == "included":
                    bank[sid] = events
    save("events.json.gz", bank, verify)
    save("roster.json.gz", ledger, verify)
    save("seal.json", dict(archive_sha256=[x[1] for x in OBJECTS],bytes=sum(x[0] for x in OBJECTS), revision=REV,
                           files={p:digest((HERE/p).read_bytes()) for p in ("events.json.gz","roster.json.gz","extract.py")}), verify)
    print(dict(Counter(x["status"] for x in ledger.values())), len(bank), sum(map(len,bank.values())))


if __name__ == "__main__":
    main("--verify" in __import__("sys").argv)
