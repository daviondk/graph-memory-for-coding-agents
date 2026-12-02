"""Pin public trace archives and retain only anonymous observed search/read timing."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import shlex
import sys

import requests

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round71/next_read_external"))
import prepare as native

HARD = "a7c92197ad720cb025d685f28dbbd6e1c11c8169"
ROOT = "https://huggingface.co/datasets/ibragim-bad/hard12-trajectories"
PI = {
    "Terra": ("terra-6.1-high-pi", 1985621, "664b9da8e81ad6ff3305a3d895c5bea2f73d4e2b3f160a45ecb599da823ae5c0"),
    "Kimi": ("kimi-k3.1-pro-pi", 3012113, "6f6842ed90191ea6a05282f29a66a7ef1a4cd46855612fc9d47ac6c62defe325"),
}
ROSTER = {
    "csstree-shorthand-expansion-compression", "happy-dom-deterministic-intersectionobserver",
    "helm-array-merge-strategies", "sqlfmt-create-table-ddl-formatting",
    "termenv-preserve-ansi-resets", "react-lead-form", "batched-eval-parity",
}
ERROR = re.compile(r"^(?:error\b|tool execution failed|ENOENT\b|no such file|permission denied|command exited with (?:code|status) [1-9])", re.I)


def persist(name, obj, verify):
    path = HERE / name
    data = (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if verify:
        old = path.read_bytes()
        assert data == (gzip.decompress(old) if name.endswith(".gz") else old), name
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


def get(url, size, digest):
    response = requests.get(url + "?download=true", timeout=(18, 90))
    response.raise_for_status()
    buf = response.content
    assert len(buf) == size and sha256(buf).hexdigest() == digest
    return buf


def safe_path(raw, cwd):
    if not isinstance(raw, str) or not raw or raw != raw.strip() or raw.endswith("/"):
        return None
    while raw.startswith("./"):
        raw = raw[2:]
    if not raw or "\\" in raw or "//" in raw:
        return None
    absolute = raw.startswith("/")
    path = raw.lstrip("/")
    if not native.PATH.fullmatch(path):
        return None
    parts = path.split("/")
    if any(v in (".", "..") or v in native.SPECIAL or v.startswith(".env.") for v in parts):
        return None
    if path.endswith((".key", ".pem")):
        return None
    ok, _ = native.extract.parse_paths({"content": path})
    if ok != "accepted":
        return None
    if absolute:
        return "/" + path
    return (cwd.rstrip("/") + "/" if cwd else "relative/") + path


def classify(command):
    if not isinstance(command, str) or any(t in command for t in ("\n", ";", "|", "&", ">", "<", "$", chr(96), "\\\n")):
        return None
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if not parts:
        return None
    program, args = parts[0], parts[1:]
    if parts in (["pwd"], ["pwd", "-P"]):
        return "pwd"
    if program == "git" and args and args[0] == "ls-files" and all(not x.startswith("-") or x == "--" for x in args[1:]):
        return "list"
    if program == "find" and any(args[i:i+2] == ["-type", "f"] for i in range(len(args))) and all(
        x in ("-type", "-name", "-iname", "-path", "-ipath", "-maxdepth", "-mindepth", "-print", "-a", "-o")
        for x in args if x.startswith("-")):
        return "list"
    if program not in ("rg", "grep"):
        return None
    if any(x in args for x in ("--files-without-match", "--files-without-matches", "--json", "--stats", "--count", "-c", "-L", "--vimgrep")):
        return None
    if program == "rg" and "--files" in args:
        return "list"
    if "--files-with-matches" in args or any(re.fullmatch(r"-[a-zA-Z]*l[a-zA-Z]*", x) for x in args):
        return "list"
    if "--line-number" in args or any(re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", x) for x in args):
        return "content"
    return None


def paths(content, mode, cwd):
    if not isinstance(content, str) or not content.strip() or ERROR.match(content.lstrip()):
        return []
    lines = content.strip().splitlines()
    if len(lines) > (200 if mode == "content" else 20):
        return []
    out = []
    for line in lines:
        if mode == "content":
            m = re.match(r"^([^:\n]+?):\d+:", line)
            if not m:
                return []
            line = m[1]
        path = safe_path(line, cwd)
        if path is None or (mode == "list" and path in out):
            return []
        if path not in out:
            out.append(path)
    return out if len(out) <= 20 else []


def pi_episode(sid, fixture, agents):
    counts, reads, search = Counter(), [], []
    assert len(agents) == 1, "multi-agent contexts need separate clocks"
    pending, addresses = {}, {}
    sequence, cwd = 0, None

    def address(path):
        f = native.file_id(sid, path)
        assert addresses.setdefault(f, path) == path
        return f

    for msg in agents[0]["messages"]:
        if msg["role"] == "assistant":
            for call in msg["tool_calls"] or []:
                sequence += 1
                tool, uid = call["name"], call["id"]
                if tool not in ("read", "bash"):
                    continue
                try:
                    args = json.loads(call["arguments"])
                except (ValueError, TypeError):
                    continue
                if not isinstance(args, dict):
                    continue
                assert uid not in pending
                if tool == "read":
                    counts["read_start"] += 1
                    pending[uid] = (sequence, "read", safe_path(args.get("path"), cwd), len(reads))
                    reads.append([sequence, None, False, None])
                else:
                    counts["bash_start"] += 1
                    mode = classify(args.get("command"))
                    if mode:
                        counts[mode + "_start"] += 1
                        pending[uid] = (sequence, mode, cwd, None)
        elif msg["role"] == "tool":
            sequence += 1
            item = pending.pop(msg["tool_call_id"], None)
            if item is None:
                continue
            start, mode, path, index = item
            content = msg["content"]
            if mode == "read":
                ok = bool(isinstance(content, str) and content.strip() and not ERROR.match(content.lstrip()))
                reads[index][1:] = [sequence, ok, address(path) if ok and path is not None else None]
                counts["read_ok_address"] += int(bool(ok and path is not None))
            elif mode == "pwd":
                if isinstance(content, str) and re.fullmatch(r"/[\w./@+-]*", content.strip()) and ".." not in content.strip().split("/"):
                    cwd = content.strip()
                    counts["pwd_ok"] += 1
            else:
                found = paths(content, mode, path)
                if found:
                    counts[mode + "_ok"] += 1
                    search.append([start, sequence, mode, [address(v) for v in found]])
    counts["unclosed_reads"] = sum(x[1] is None for x in reads)
    uid = native.extract.anon("hard12-task", fixture)
    return dict(task=uid, project=uid, reads=reads, search=search), counts


def hard_panel(label, spec):
    import pyarrow.parquet as pq

    name, size, expected = spec
    raw = get(f"{ROOT}/resolve/{HARD}/data/{name}.parquet", size, expected)
    pf = pq.ParquetFile(io.BytesIO(raw))
    frame = pf.read(columns=["task", "attempt", "trial_id"])
    included = [i for i, t in enumerate(frame["task"].to_pylist()) if t in ROSTER]
    assert len(included) == 3 * len(ROSTER)
    frame = frame.take(included).append_column("agents", pf.read(columns=["agents"]).take(included)["agents"])
    episodes, counts, attempts = {}, Counter(), set()
    for r in frame.to_pylist():
        fixture = r["task"]
        key = (fixture, r["attempt"])
        assert key not in attempts
        attempts.add(key)
        sid = native.extract.anon("hard12/" + label, r["trial_id"])
        assert sid not in episodes
        episode, cc = pi_episode(sid, fixture, r["agents"])
        episodes[sid] = episode
        counts.update(cc)
    return episodes, dict(archive_sha256=expected, bytes=size, source_rows=pf.metadata.num_rows,
                          eligible=len(episodes), counts=dict(counts))


def july_panel(i, spec, allowed):
    ext = native.extract
    size, expected = spec
    raw = get(f"{ext.SOURCE}/resolve/{ext.REV}/trajectories/claude-code/run_{i}.jsonl.gz", size, expected)
    episodes, counts = {}, Counter()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        for line in stream:
            obj = json.loads(line)
            counts["source_rows"] += 1
            if ext.anon("task", obj["instance_id"]) not in allowed:
                continue
            meta, _ = ext.project(obj, i)
            if meta["status"] != "included":
                continue
            sid = ext.anon("trace", obj["trajectory_id"])
            assert sid not in episodes
            episodes[sid], qc = native.record(obj, sid, meta)
            counts.update(qc)
    assert counts["source_rows"] == 111
    return episodes, dict(archive_sha256=expected, bytes=size, eligible=len(episodes), counts=dict(counts))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel", choices=[*PI, "Claude0", "Claude1", "Claude2"])
    args = cli.add_mutually_exclusive_group(required=True)
    args.add_argument("--collect", action="store_true")
    args.add_argument("--verify", action="store_true")
    a = cli.parse_args()
    if a.panel in PI:
        eps, quality = hard_panel(a.panel, PI[a.panel])
    else:
        allowed = {r["task"] for r in json.loads(gzip.decompress((native.HERE / "episodes.json.gz").read_bytes())).values()}
        i = int(a.panel[-1])
        eps, quality = july_panel(i, (native.extract.OBJECTS + [native.RUN2])[i], allowed)
    persist(a.panel + ".json.gz", eps, a.verify)
    persist(a.panel + ".source.json", quality, a.verify)
    print(a.panel, len(eps), quality["counts"])
