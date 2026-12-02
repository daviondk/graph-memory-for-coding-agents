"""Stream the pinned native Cursor panels and project only anonymized events."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import sys

import requests

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round82" / "replication"
sys.path.insert(0, str(OLD))
import prepare as archive

CALIBRATION = "622acd09a19c70dfa434"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def get(name):
    data = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def put(name, value, verify):
    path = HERE / name
    data = (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode()
    data = gzip.compress(data, mtime=0) if name.endswith(".gz") else data
    if verify:
        require(path.read_bytes() == data, name)
    else:
        with path.open("xb") as f:
            f.write(data)


def absolute(value):
    if not isinstance(value, str) or not value.startswith("/") or value.startswith("//"):
        return None
    if any(ord(c) < 32 for c in value) or "\\" in value or ".." in value.split("/"):
        return None
    path = posixpath.normpath(value)
    return path if path != "/" else None


def opened(args, e):
    if e.get("status") != "success" or e.get("error"):
        return "unsuccessful", None
    if e.get("omitted_reason") or e.get("truncated") or e.get("completeness") == "partial":
        return "partial", None
    obj = e.get("content")
    good = obj.get("success") if isinstance(obj, dict) else None
    if not isinstance(good, dict):
        return "unstructured", None
    before, after = absolute(args.get("path")), absolute(good.get("path"))
    if before is None or before != after:
        return "ambiguous_address", None
    return "accepted", after


def linked(e):
    def declares(obj):
        return isinstance(obj, dict) and any(
            val and any(s in str(key).lower() for s in ("parent", "branch", "subagent", "thread"))
            for key, val in obj.items())
    return (e["type"] == "agent_step" or declares(e) or declares(e.get("invocation"))
            or (e["type"] == "tool_call" and e.get("tool") in
                {"task", "agent", "spawn_agent", "subagent", "launch_agent", "delegate"}))


def project(row, uid, prior):
    """IDs are dense only within a trace, issued on completed observations."""
    seqs = [e["seq"] for e in row["events"]]
    if seqs != sorted(set(seqs)):
        return "sequence", None
    if any(linked(e) for e in row["events"]):
        return "lineage", None
    pending, seen, codes, targets = {}, set(), {}, {}
    census = Counter()
    groups, accepted = [], []
    block = None

    def address(path):
        return codes.setdefault(path, len(codes) + 1)

    for e in row["events"]:
        kind, seq = e["type"], e["seq"]
        if kind not in {"tool_call", "tool_result"}:
            if not pending:
                block = None
            continue
        if block is None:
            block = [seq, [], []]
            groups.append(block)
        ident = e.get("tool_call_id")
        if not isinstance(ident, str) or not ident:
            return "call_id", None
        if kind == "tool_call":
            if ident in seen:
                return "duplicate_call", None
            seen.add(ident)
            tool = e.get("tool")
            args = e.get("input") or {}
            pending[ident] = (seq, tool, args if tool in {"read", "grep"} else {})
            if tool == "read":
                block[1].append(seq)
                targets[seq] = [0, "unclosed"]
            continue
        if ident not in pending:
            return "unmatched_result", None
        start, tool, args = pending.pop(ident)
        if tool == "read":
            status, path = opened(args, e)
            code = address(path) if path else 0
            targets[start] = [code, status]
            if code:
                block[2].append([seq, start, code])
        elif tool == "grep":
            _, paths = archive.parse_result(e, args)
            if paths:
                old_ids = [int(sha256(("r82-cursor/" + uid + "/" + p).encode()).hexdigest()[:13], 16)
                           for p in paths]
                accepted.append([seq, old_ids])
                absolute_paths = [absolute(posixpath.join(*p.split("\0"))) for p in paths]
                require(all(absolute_paths), "nonabsolute search address")
                require(len(set(absolute_paths)) == len(absolute_paths), "colliding canonical paths")
                block[2].append([seq, 0, [address(p) for p in absolute_paths]])
    require(accepted == prior, "search mismatch against R82")
    census.update(raw_blocks=len(groups), raw_tool_calls=len(seen), projected_searches=len(accepted),
                  addresses=len(codes), unclosed_tool_calls=len(pending),
                  read_blocks=sum(bool(b[1]) for b in groups), read_starts=len(targets))
    census.update("read_" + value[1] for value in targets.values())
    if groups and groups[0][0] == 0:
        require(all(s != 0 for _, starts, _ in groups for s in starts), "zero read-start sentinel")
    return "included", ([b for b in groups if b[1] or b[2]], targets, dict(census))


def prepare(verify):
    roster = archive.load(OLD / "roster.json.gz")
    searches = archive.load(OLD / "events.json.gz")
    ledger, inputs, labels = {}, {}, {}
    with requests.Session() as session:
        for run in archive.OBJECTS:
            for row in archive.slices(session, run):
                uid = archive.anon("trace", row["trajectory_id"])
                entry = roster[uid]
                require(uid not in ledger and entry["task"] == archive.anon("task", row["instance_id"])
                        and entry["project"] == archive.anon("project", row["repository"] or "")
                        and entry["run"] == run, "archive roster")
                status = entry["status"]
                meta = {key: entry[key] for key in ("run", "task", "project")}
                if status == "included" and meta["task"] == CALIBRATION:
                    status = "read_schema_calibration"
                if status == "included":
                    status, payload = project(row, uid, searches[uid])
                    if payload:
                        inputs[uid], local, meta["counts"] = payload
                        labels[uid] = [[start, values[0]] for start, values in sorted(local.items())]
                ledger[uid] = dict(meta, status=status)
    require(set(ledger) == set(roster), "complete author roster")
    put("inputs.json.gz", inputs, verify)
    put("targets.json.gz", labels, verify)
    put("roster.json.gz", ledger, verify)
    print("Projected sessions", len(inputs), "out of", len(ledger), "allowlist and exclusions", Counter(
        x["status"] for x in ledger.values()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    prepare(cli.parse_args().verify)

