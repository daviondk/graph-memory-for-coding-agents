"""Validate pure algorithm capabilities, then run in an isolated child with time/RSS limits."""
import ast
import builtins
import collections
import copy
import functools
import itertools
import json
import math
import operator
import os
import re
import statistics
import string
import subprocess
import sys
import time
import typing
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = {m.__name__: m for m in (math, typing, collections, functools, itertools, operator, re, statistics, string)}
PURE = set("abs all any bool chr dict divmod enumerate filter float frozenset int isinstance len list map max min next ord pow range reversed round set slice sorted str sum tuple zip Exception ValueError IndexError KeyError TypeError AssertionError StopIteration object".split())
METHODS = set("append extend pop remove clear copy insert reverse sort count index update add discard union intersection difference issubset issuperset get keys values items setdefault lower upper title strip lstrip rstrip split join find rfind replace startswith endswith isdigit isalpha isalnum islower isupper isspace capitalize swapcase splitlines partition rpartition bit_length".split())
LIBNAMES = set("List Tuple Dict Union Optional Any Iterable Set Counter defaultdict deque reduce accumulate chain combinations permutations product repeat takewhile groupby itemgetter add mul gcd lcm isqrt sqrt floor ceil factorial log log2 pi inf isclose fabs prod mean median ascii_lowercase ascii_uppercase digits punctuation".split())
FORBIDDEN = (ast.ClassDef, ast.Global, ast.Nonlocal, ast.With, ast.AsyncWith, ast.AsyncFunctionDef, ast.AsyncFor,
             ast.Await, ast.Yield, ast.YieldFrom, ast.Delete)
class Limit(Exception):
    pass


def validate(source):
    try:
        tree = ast.parse(source)
        compile(tree, "<checked>", "exec")
    except (SyntaxError, ValueError):
        return False
    local = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            local.add(n.id)
        elif isinstance(n, ast.arg):
            local.add(n.arg)
        elif isinstance(n, ast.FunctionDef):
            local.add(n.name)
            if n.decorator_list:
                return False
        elif isinstance(n, ast.alias):
            local.add(n.asname or n.name)
    for n in ast.walk(tree):
        if isinstance(n, FORBIDDEN):
            return False
        if isinstance(n, ast.Attribute) and n.attr not in METHODS | LIBNAMES:
            return False
        if isinstance(n, ast.Import) and any(a.name not in MODULES for a in n.names):
            return False
        if isinstance(n, ast.ImportFrom) and (n.level != 0 or n.module not in MODULES or any(a.name not in LIBNAMES for a in n.names)):
            return False
        if isinstance(n, ast.Name) and (n.id.startswith("__") or n.id not in local | PURE | set(MODULES) | LIBNAMES):
            return False
    return True


def literals(test):
    """Extract direct literal checks from check(candidate), preserving lexical order."""
    try:
        tree = ast.parse(test)
        fun = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "check")
        name = fun.args.args[0].arg
    except (SyntaxError, StopIteration, IndexError):
        return [], 0
    checks = sorted((n for n in ast.walk(fun) if isinstance(n, ast.Assert)), key=lambda n: (n.lineno, n.col_offset))
    out = []
    for stmt in checks:
        node = stmt.test
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.Is)):
            call, right = node.left, node.comparators[0]
            try:
                want = ast.literal_eval(right)
            except (ValueError, SyntaxError):
                continue
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            call, want = node.operand, False
        elif isinstance(node, ast.Call):
            call, want = node, True
        else:
            continue
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == name and not call.keywords):
            continue
        try:
            args = tuple(ast.literal_eval(a) for a in call.args)
        except (ValueError, SyntaxError):
            continue
        strict_bool = isinstance(node, (ast.Call, ast.UnaryOp))
        out.append(dict(args=repr(args), expect=repr(want), truth=bool(strict_bool)))
    return out, len(checks)


def worker(job):
    source, entry = job["source"], job["entry"]
    if not validate(source):
        return {"status": "unapproved_source"}
    def import_pure(name, *args, **kwargs):
        if name not in MODULES:
            raise PermissionError
        return MODULES[name]
    allowed = {k: getattr(builtins, k) for k in PURE}
    allowed["__import__"] = import_pure
    env = {"__builtins__": allowed}
    src = compile(source, "<candidate>", "exec")
    suite = None
    if "suite" in job:
        try:
            t = ast.parse(job["suite"])
            t.body = [n for n in t.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                      and isinstance(n.value.func, ast.Name) and n.value.func.id == "check")]
            # The official harness can call its candidate by name in a final top-level expression above.
            suite_src = ast.unparse(t)
            if not validate(suite_src):
                return {"status": "unapproved_suite"}
            suite = compile(t, "<oracle>", "exec")
        except (SyntaxError, ValueError):
            return {"status": "unapproved_suite"}
    def deny(event, _):
        if event == "open" or event.startswith(("socket.", "subprocess.", "ctypes.", "winreg.", "os.")):
            raise PermissionError("ambient capability")
    sys.addaudithook(deny)
    exec(src, env)
    fn = env[entry]
    if suite is not None:
        exec(suite, env)
    def bounded(f, *args):
        seen, steps = set(), 0
        def trace(frame, event, arg):
            nonlocal steps
            if frame.f_code.co_filename in ("<candidate>", "<oracle>") and event == "line":
                steps += 1
                if steps > 450000:
                    raise Limit
                if frame.f_code.co_filename == "<candidate>":
                    seen.add(frame.f_lineno)
            return trace
        sys.settrace(trace)
        try:
            return "value", f(*args), sorted(seen)
        except Limit:
            return "budget", "step_limit", sorted(seen)
        except BaseException as e:
            return "exception", type(e).__name__, sorted(seen)
        finally:
            sys.settrace(None)
    if suite is not None:
        kind, val, _ = bounded(env["check"], fn)
        return {"status": "ok", "passed": kind == "value", "outcome": kind,
                "exception": None if kind == "value" else val}
    observed = []
    for item in job["cases"]:
        args = ast.literal_eval(item["args"])
        want = ast.literal_eval(item["expect"])
        kind, value, lines = bounded(fn, *copy.deepcopy(args))
        match = kind == "value" and ((bool(value) == want) if item["truth"] else (value == want))
        observed.append(dict(**item, kind=kind, value=repr(value)[:400], match=bool(match), lines=lines))
    return {"status": "ok", "observations": observed}


def sandbox(job):
    import psutil
    cmd = [sys.executable, "-I", "-B", str(HERE / "safe69.py"), "worker"]
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    data = json.dumps(job, ensure_ascii=True).encode()
    started = time.monotonic()
    child = psutil.Process(proc.pid)
    first = True
    while True:
        try:
            out, err = proc.communicate(input=data if first else None, timeout=.07)
            if proc.returncode:
                return {"status": "worker_failure", "reason": err.decode(errors="replace")[-140:]}
            return json.loads(out)
        except subprocess.TimeoutExpired:
            first = False
        try:
            mem = child.memory_info().rss
        except psutil.NoSuchProcess:
            mem = 0
        if time.monotonic() - started > 3 or mem > 190 * 1024 * 1024:
            proc.kill()
            proc.communicate()
            return {"status": "worker_budget"}


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    print(json.dumps(worker(json.loads(sys.stdin.buffer.read())), ensure_ascii=True))
