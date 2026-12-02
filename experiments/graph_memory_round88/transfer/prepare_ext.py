"""Prospective Hard12 replication with an explicitly displayed-prefix adapter."""
import argparse
import importlib.util
import io
import json
from pathlib import Path
import re
import shlex

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("r88_prepare", HERE / "prepare.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
native = base.native
PI = {
    "QwenPi": ("qwen3.8-27b-pi", 2591150, "6881cedaadec8935487af299b96752161f3ea97be5fc358c325b092472f69ab7"),
    "LunaPi": ("luna-6-pi", 1931298, "a7a69bf95935122eb1a9b076de747689f22009b643c2baf0eb02d5fbc095a695"),
}
# The command is parsed only; there is no shell invocation.
BAD = re.compile(r"[;&|<>$" + chr(96) + r"\n\r]")
MARK = re.compile(r"^(?:command exited with (?:code|status)|\[?(?:output (?:was )?truncated|showing lines \d|truncated output)|(?:grep|rg|find|ls|bash|sh):|permission denied|no such file)", re.I)
OLD_CLASSIFY = base.classify
OLD_PATHS = base.paths


def directory(path):
    if not isinstance(path, str) or not path or path.startswith("-") or ".." in path.split("/"):
        return None
    if not re.fullmatch(r"/?(?:[\w.@+-]+/)*[\w.@+-]*/?", path):
        return None
    if any(v in native.SPECIAL for v in path.split("/")):
        return None
    return path


def classify(command):
    if not isinstance(command, str) or "\n" in command or "\r" in command:
        return None
    # Tokenization respects quoted regexes, rejects shell effects/ambiguous operators.
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        words = list(lexer)
    except ValueError:
        return None
    if words in (["pwd"], ["pwd", "-P"]):
        return "pwd"
    cd = "."
    if len(words) >= 4 and words[0] == "cd" and words[2] == "&&":
        cd = directory(words[1])
        if cd is None:
            return None
        words = words[3:]
    if "|" in words:
        at = words.index("|")
        terminal = words[at + 1:]
        head = (terminal == ["head"] or
                len(terminal) == 2 and terminal[0] == "head" and re.fullmatch(r"-[1-9]\d{0,3}", terminal[1]) or
                len(terminal) == 3 and terminal[:2] == ["head", "-n"] and re.fullmatch(r"[1-9]\d{0,3}", terminal[2]))
        if not head:
            return None
        words = words[:at]
    if not words or any(w in (";", "&&", "||", "|", "&", ">", ">>", "<") or any(c in w for c in ("$", chr(96))) for w in words):
        return None
    prog, args = words[0], words[1:]
    mode = None
    if prog == "ls":
        valid = ("-a", "-A", "-1", "-p", "-F", "-1a", "-a1", "-1A", "-Ap", "--")
        if any(s.startswith("-") and s not in valid for s in args):
            return None
        operands = [s for s in args if not s.startswith("-")]
        if len(operands) > 1:
            return None
        d = directory(operands[0] if operands else ".")
        if d is None:
            return None
        mode = "ls"
    elif prog in ("grep", "rg"):
        if any(s in args for s in ("-c", "-L", "-h", "--no-filename", "--json", "--stats", "--count", "--vimgrep", "--files-without-match", "--files-without-matches")):
            return None
        d = "."
        mode = "list" if any(s in ("--files", "--files-with-matches") or re.fullmatch(r"-[a-zA-Z]*l[a-zA-Z]*", s) for s in args) else "located"
    else:
        d = "."
        mode = OLD_CLASSIFY(shlex.join(words))
        if mode not in ("list", "content"):
            return None
    # The base collector accepts an arbitrary string search kind and feeds it to paths().
    return json.dumps([mode, cd, d], separators=(",", ":"))


def join(root, suffix):
    if suffix in (".", "./"):
        return root
    while suffix.startswith("./"):
        suffix = suffix[2:]
    if suffix.startswith("/"):
        return suffix.rstrip("/") or "/"
    return ((root or "relative").rstrip("/") + "/" + suffix.rstrip("/"))


def paths(content, encoded, cwd):
    mode, cd, d = json.loads(encoded)
    if not isinstance(content, str) or not content.strip():
        return []
    lines = content.strip().splitlines()
    if len(lines) > (200 if mode in ("located", "content") else 20) or any(MARK.match(l.lstrip()) for l in lines):
        return []
    prefix = join(join(cwd, cd), d)
    out = []
    for line in lines:
        if mode in ("located", "content"):
            match = re.match(r"^([^:\n]+?):(?:\d+:)?", line)
            if not match:
                return []
            line = match[1]
        elif mode == "ls":
            if line.endswith("/") or line in (".", ".."):
                continue
            # Only file-shaped names. A listing may include ordinary directory names.
            if re.fullmatch(r"[\w+-]+", line) and line not in native.extract.SPECIAL:
                continue
            if line.endswith(("@", "=", "|")) or "/" in line:
                return []
            if line.endswith("*"):
                line = line[:-1]
            if not line or line in (".", ".."):
                return []
        name = base.safe_path(line, prefix)
        if name is None or (mode in ("ls", "list") and name in out):
            return []
        if name not in out:
            out.append(name)
    return out if len(out) <= 20 else []


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel", choices=PI)
    args = cli.add_mutually_exclusive_group(required=True)
    args.add_argument("--collect", action="store_true")
    args.add_argument("--verify", action="store_true")
    a = cli.parse_args()
    base.classify, base.paths = classify, paths
    eps, meta = base.hard_panel(a.panel, PI[a.panel])
    # Strip any command-local directory arguments from aggregate counts and mode tags.
    counts = {}
    for key, n in meta["counts"].items():
        if key.startswith("["):
            head, last = key.rsplit("_", 1)
            key = json.loads(head)[0] + "_" + last
        counts[key] = counts.get(key, 0) + n
    for v in eps.values():
        for event in v["search"]:
            event[2] = json.loads(event[2])[0]
    meta["counts"] = counts
    base.persist(a.panel + ".json.gz", eps, a.verify)
    base.persist(a.panel + ".source.json", meta, a.verify)
    print(a.panel, counts)
