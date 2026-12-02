"""Only earlier, directly observed public tool sessions. Neither target ranks nor gold."""
import json
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

# Mirrors R70's masking. Keep complete tokens plus snake/camel-case components.
MASK = re.compile(r"https?://\S+|\b[\w.-]+__[\w.-]+-\d+\b|\B#\d+\b|\b[0-9a-f]{32,64}\b|\b(?:PR|issue|pull[ -]request|ticket|GH|bug|changeset)\s*[-:#]?\s*\d{2,}\b|\b(?:pulls?|issues?|tickets?)/\d+\b|\b(?:commit|revision|changeset)\s+[0-9a-f]{7,40}\b", re.I)
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
PARTS = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b|_)|[A-Z]?[a-z]+|[A-Z]+")
NUMBERED = re.compile(r"(?m)^[ \t]*\d+(?:\t|[ \t]*→)")
DEFS = re.compile(r"(?m)^[ \t]*(?:async[ \t]+)?(?:class|def)[ \t]+([a-zA-Z_]\w*)")
EXIT = re.compile(r"(?im)^[ \t]*Exit code[ :\t]+(-?\d+)[ \t]*[.]?[ \t]*$")


def terms(value):
    tokens = set()
    for word in IDENT.findall(MASK.sub(" ", value)):
        tokens.update(w.lower() for w in [word, *PARTS.findall(word)] if len(w) >= 3)
    return tokens


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(b.get("text", "") for b in value if isinstance(b, dict) and b.get("type") == "text")
    return ""


def right(name, args, result):
    if name not in ("Read", "Edit", "MultiEdit"):
        return set()
    parts = PurePosixPath(str(args.get("file_path", "")).replace("\\", "/")).parts
    if "testbed" not in parts or ".." in parts:
        return set()
    path = "/".join(parts[parts.index("testbed") + 1:])
    if not path:
        return set()
    if name == "Read":
        if not NUMBERED.search(result):
            return set()
        excerpt = NUMBERED.sub("", result[:4096])
    else:
        edits = [e for e in args.get("edits", [args]) if isinstance(e, dict)
                 and isinstance(e.get("old_string"), str) and isinstance(e.get("new_string"), str)
                 and e["old_string"] != e["new_string"]]
        if not edits:
            return set()
        excerpt = "\n".join(s for e in edits for s in (e["old_string"], e["new_string"]))[:4096]
    return terms(" ".join([path, *DEFS.findall(excerpt)]))


def observations(raw, stats):
    actions = defaultdict(list)
    replies = defaultdict(list)
    group_start = {}
    for i, line in enumerate(raw.splitlines()):
        try:
            row = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            stats["malformed_lines"] += 1
            continue
        if row.get("isSidechain"):
            continue
        msg = row.get("message") or {}
        blocks = msg.get("content")
        if not isinstance(blocks, list):
            continue
        for b in blocks:
            if not isinstance(b, dict):
                continue
            if row.get("type") == "assistant" and b.get("type") == "tool_use":
                mid = msg.get("id")
                # Unknown message IDs still occupy an opportunity in the horizon.
                group_start.setdefault(mid or ("anonymous", i), i)
                actions[b.get("id")].append((i, mid, b.get("name"), b.get("input") or {}))
            if row.get("type") == "user" and b.get("type") == "tool_result":
                replies[b.get("tool_use_id")].append((i, bool(b.get("is_error")), text(b.get("content"))))
    groups = sorted(group_start, key=group_start.get)
    index = {mid: j for j, mid in enumerate(groups)}
    starts = [group_start[mid] for mid in groups]
    obs = []
    anchors = defaultdict(list)
    for tid, items in actions.items():
        rec = replies.get(tid, [])
        if not tid or len(items) != 1 or len(rec) != 1 or not items[0][1] or rec[0][0] <= items[0][0]:
            stats["unpaired_actions"] += 1
            continue
        i, mid, name, args = items[0]
        j, flagged, result = rec[0]
        group = index[mid]
        failed = flagged or (name == "Bash" and any(int(m) for m in EXIT.findall(result)))
        stats["confirmed_actions"] += 1
        if failed:
            stats["failed_calls"] += 1
            stats["failed_" + name] += 1
            crop = result if len(result) <= 4096 else result[:2048] + " " + result[-2048:]
            left = terms(crop)
        else:
            left = set()
            clues = right(name, args, result)
            if clues:
                anchors[group].append((tid, clues))
                stats["confirmed_anchors"] += 1
        obs.append((group, i, tid, j, name, failed, left))
    edges = []
    successes = defaultdict(list)
    for group, i, tid, end, name, fail, left in sorted(obs):
        for g in range(group + 1, min(len(groups), group + 6)):
            # Exclude an entire ambiguous decision round, even if a sibling starts later.
            if starts[g] <= end or not anchors[g]:
                continue
            ids = frozenset(a for a, _ in anchors[g])
            clues = set().union(*(s for _, s in anchors[g]))
            if fail:
                edges.append((group, i, name, left, ids, clues))
                stats["failure_to_anchor"] += 1
                stats["individual_links"] += len(ids)
            else:
                successes[name].append((group, i, ids, clues))
            break
    out = []
    for group, i, name, left, ids, clues in edges:
        comps = [v for v in successes[name] if v[2] != ids]
        matched = min(comps, key=lambda x: (abs(x[0]-group), x[0], x[1]))[3] if comps else set()
        stats["edges_with_matched_success"] += bool(comps)
        out.append((left, clues, matched))
    return out


def variants(edges):
    if not edges:
        return {k: [] for k in ("linked", "flattened", "rewired", "matched_success")}
    lefts, rights, controls = zip(*edges)
    both = [(set.union(*lefts), set.union(*rights))]
    return dict(linked=list(zip(lefts, rights)), flattened=both,
                rewired=list(zip(lefts, rights[1:] + rights[:1])),
                matched_success=list(zip(lefts, controls)))
