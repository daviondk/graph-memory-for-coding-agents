"""Extract anonymized observations from NVIDIA's pinned, bounded Parquet shard."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import posixpath
import re
import shlex
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parents[1]
PIN = "4fa4c2ae9afc6b397bc50391d43450c79993c138"
SHA = "6c60e4340385ec843f3388f2eed17f24666c593bea9412eb29704f52eea8c106"
SIZE = 8503470
URL = f"https://huggingface.co/datasets/nvidia/Open-SWE-Traces/resolve/{PIN}/data/claudecode/qwen38_27b/scale-swe/train-00006-of-00007.parquet"
SENSITIVE = re.compile(r"\b(?:security|insecure|vulnerab\w*|CVE|CWE|exploit\w*|malicious|malware|stealth|phishing|injection|bypass|credential\w*|denial.of.service|privilege escalation|adversarial|attack\w*|cryptograph\w*|encryption|decryption|weapon\w*|path traversal|penetration test\w*|shellcode|ransomware)\b", re.I)
SENSITIVE_REPO = re.compile(r"mcuboot|pyasn1|cryptograph|malware|exploit|pentest|security|offsec|pwntools", re.I)
LINE_NUMBER = re.compile(r"^\s*\d+(?:\t|\s*→)")
DIRECTORY_CHANGE = re.compile(r"(?:^|[\s;&|()])(?:cd|pushd|popd)\s+(?!-h)")


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def store(name, value, verify):
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True,
                     **({"separators": (",", ":")} if name.endswith(".gz") else {"indent": 2})).encode() + b"\n"
    target = HERE / name
    if verify:
        data = target.read_bytes()
        assert (gzip.decompress(data) if name.endswith(".gz") else data) == raw, name
    else:
        target.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0) if name.endswith(".gz") else raw)


def acquire(path):
    if not path.exists():
        with urlopen(URL, timeout=45) as response:
            data = response.read(SIZE + 1)
        if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA:
            raise ValueError("Unexpected shard")
        path.write_bytes(data)
    if path.stat().st_size != SIZE or hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError("Shard hash mismatch")


def prior_repos():
    base = EXPERIMENTS / "graph_memory_round64/trace_read"
    manifest = json.loads((base / "inputs.json").read_bytes())
    data = (base / "sequences.json.gz").read_bytes()
    assert hashlib.sha256(data).hexdigest() == manifest["episodes_sha256"]
    old = {r["repo"] for r in json.loads(gzip.decompress(data))}
    assert len(old) == manifest["repositories"] == 12
    second = json.loads((EXPERIMENTS / "graph_memory_round67/unseen/cohort.json").read_bytes())
    return old, set(second["eligible"])


def select(rows):
    old, second = prior_repos()
    used = set()
    cohort, ledger = [], []
    for r in sorted(rows, key=lambda x: digest(x["trajectory_id"])):
        repo, task = r["repo"], r["instance_id"]
        prompt = next((m["content"] for m in r["messages"] if m["role"] == "user"), "") or ""
        issue = re.search(r"--- BEGIN ISSUE ---(.*?)--- END ISSUE ---", prompt, re.S)
        reason = "selected"
        if digest("repo-v1/" + repo)[:16] in old or repo in second:
            reason = "previous_panel_repo"
        elif not issue or not issue[1].strip():
            reason = "no_delimited_issue"
        elif SENSITIVE_REPO.search(repo) or SENSITIVE.search(issue[1]):
            reason = "sensitive_domain"
        elif (repo, task) in used:
            reason = "duplicate_task"
        elif len(cohort) >= 64:
            reason = "cap"
        if reason == "selected":
            used.add((repo, task))
            cohort.append(r)
        ledger.append([digest(r["trajectory_id"]), digest(repo), digest(task), reason])
    return cohort, ledger


def scope_path(text, root, moved):
    text = text.strip()
    if (not text or text.startswith(("~", "-")) or any(ord(c) < 32 for c in text)
            or any(c in text for c in ('\\', '\x00', ':', '*', '?', '<', '>', '|', '"'))
            or text.endswith("/") or text in (".", "..") or len(text) > 1024):
        return None
    if text.startswith("/"):
        addr = posixpath.normpath(text)
    elif not moved:
        addr = posixpath.normpath(posixpath.join(root, text))
    else:
        return None
    if not addr.startswith(root.rstrip("/") + "/"):
        return None
    return posixpath.relpath(addr, root)


def query_type(cmd):
    # A deliberately small single-command grammar. Ordinary glob arguments are
    # fine; control operators and formatting options invalidate the certificate.
    if not cmd or any(c in cmd for c in ("\n", "\r", ";", "|", "&", ">", "<", "`", "$", "(", ")")):
        return None
    try:
        tokens = shlex.split(cmd, posix=True)
    except ValueError:
        return None
    if not tokens:
        return None
    tool, args = tokens[0], tokens[1:]
    if tool == "find":
        i = 0
        while i < len(args) and not args[i].startswith("-"):
            i += 1
        file_only = False
        unary = {"-name", "-iname", "-path", "-ipath", "-maxdepth", "-mindepth", "-type"}
        while i < len(args):
            op = args[i]
            i += 1
            if op in ("-print", "-a", "-and"):
                continue
            if op not in unary or i >= len(args):
                return None
            if op == "-type":
                if args[i] != "f":
                    return None
                file_only = True
            i += 1
        return "find" if file_only else None
    if tool not in ("rg", "grep"):
        return None
    lists = False
    switches = {"--hidden", "--no-ignore", "--no-messages", "--ignore-case", "--fixed-strings",
                "--word-regexp", "--line-regexp", "--recursive", "--no-heading"}
    values = {"-g", "--glob", "-t", "--type", "-e", "--regexp", "--include", "--exclude",
              "--exclude-dir", "--max-depth"}
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            break
        if not arg.startswith("-"):
            continue
        if arg in values:
            if i == len(args):
                return None
            i += 1
        elif arg in ("--files-with-matches", "--files"):
            if arg == "--files" and tool != "rg":
                return None
            lists = True
        elif arg in switches or any(arg.startswith(v+"=") for v in values if v.startswith("--")):
            continue
        elif re.fullmatch(r"-[rRlFiEwns]+", arg):
            lists |= "l" in arg
        else:
            return None
    return tool if lists else None


def parse_paths(output, root, moved):
    lines = [p.strip() for p in (output or "").splitlines() if p.strip()]
    if not lines or len(lines) > 20:
        return None
    paths = []
    for line in lines:
        if (re.search(r"(?i)^(?:exit code|no files|error|command |find:|grep:|rg:|warning)|truncated|^\.\.\.", line)
                or re.match(r"^\[.*\]$", line)
                or (re.search(r"\s", line) and not ("/" in line or "." in line))):
            return None
        p = scope_path(line, root, moved)
        if not p:
            return None
        paths.append(p)
    if len(set(paths)) != len(paths):
        return None
    return paths


def params(call):
    value = call["function"]["arguments"]
    try:
        return json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError):
        return {}


def scan(row):
    msgs = row["messages"]
    cwd = re.search(r"(?m)^CWD:\s*(/[^\s]+)", msgs[0]["content"] or "")
    root = cwd[1].rstrip("/") if cwd else "/testbed"
    stats, events, moved = Counter(), [], False
    sid = digest(row["trajectory_id"])
    address = lambda p: digest(sid + "/" + p)[:24]
    for i, msg in enumerate(msgs):
        calls = msg.get("tool_calls") or []
        if msg["role"] != "assistant" or not calls:
            continue
        end = i + 1
        while end < len(msgs) and msgs[end]["role"] == "tool":
            end += 1
        tools = [t["function"]["name"] for t in calls]
        for tool in tools:
            stats["calls_" + tool] += 1
        commands = [params(c).get("command") or "" for c in calls if c["function"]["name"] == "Bash"]
        possible_move = any(DIRECTORY_CHANGE.search(s) for s in commands)
        if len(calls) != 1 or end != i + 2 or not calls[0]["id"]:
            stats["ambiguous_or_unanswered_groups"] += 1
            for name in tools:
                stats["omitted_group_" + name] += 1
            moved |= possible_move
            continue
        t = calls[0]["function"]["name"]
        args, out = params(calls[0]), msgs[i+1]["content"] or ""
        if t == "Read":
            p = scope_path(args.get("file_path") or "", root, moved)
            if p and any(LINE_NUMBER.match(line) for line in out.splitlines()[:3]):
                events.append([i, i+1, "read", address(p)])
                stats["reads"] += 1
            else:
                stats["invalid_read"] += 1
        elif t == "Bash":
            family = query_type(commands[0])
            if family:
                stats["file_only_grammar"] += 1
                paths = parse_paths(out, root, moved)
                if paths:
                    events.append([i, i+1, "list", [address(p) for p in paths]])
                    stats["search_" + family] += 1
                else:
                    stats["invalid_file_list"] += 1
        moved |= possible_move
    return {"repo": digest(row["repo"]), "task": digest(row["instance_id"]), "trace": sid,
            "events": events, "counts": dict(stats)}


def main():
    import pyarrow.parquet as pq
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("shard", type=Path)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    acquire(args.shard)
    rows = pq.read_table(args.shard, columns=["instance_id", "repo", "trajectory_id",
                                              "messages", "tools"]).to_pylist()
    assert len({r["trajectory_id"] for r in rows}) == len(rows)
    toolsets = Counter(tuple(sorted(json.loads(t)["name"] for t in r["tools"])) for r in rows)
    assert set(toolsets) == {("Bash", "Edit", "Read")}
    assert all("tool_call_id" not in m for r in rows for m in r["messages"])
    selected, ledger = select(rows)
    store("ledger.json.gz", ledger, args.verify)
    scans = [scan(r) for r in selected]
    store("events.json.gz", scans, args.verify)
    print(len(rows), len(selected), dict(Counter(x[-1] for x in ledger)), len({s['repo'] for s in scans}))


if __name__ == "__main__":
    main()
