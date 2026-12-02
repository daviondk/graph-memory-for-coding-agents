"""Run a bounded pure contest program with input/print supplied as memory functions."""
import ast
import builtins
import collections
import functools
import itertools
import json
import math
import operator
import os
from pathlib import Path
import re
import statistics
import string
import subprocess
import sys
import time

PURE=set("abs all any bin bool chr dict divmod enumerate filter float format frozenset int isinstance iter len list map max min next ord pow range reversed round set slice sorted str sum tuple zip input print Exception ValueError IndexError KeyError TypeError AssertionError StopIteration object".split())
METHODS=set("append extend pop remove clear copy insert reverse sort count index update add discard union intersection difference issubset issuperset get keys values items setdefault lower upper title strip lstrip rstrip split join find rfind replace startswith endswith isdigit isalpha isalnum islower isupper isspace capitalize swapcase splitlines partition rpartition bit_length".split())
LIB=set("Counter defaultdict deque reduce accumulate chain combinations permutations product repeat takewhile groupby itemgetter add mul gcd lcm isqrt sqrt floor ceil factorial log log2 pi inf isclose fabs prod mean median ascii_lowercase ascii_uppercase digits punctuation".split())
MODULES={m.__name__:m for m in (math,collections,functools,itertools,operator,statistics,string)}
DENY=(ast.ClassDef,ast.Global,ast.Nonlocal,ast.With,ast.AsyncWith,ast.AsyncFunctionDef,ast.AsyncFor,ast.Await,ast.Yield,ast.YieldFrom,ast.Delete)
class Limit(Exception):
    pass


def validate(source):
    try:
        tree=ast.parse(source);compile(tree,"<contest>","exec")
    except (ValueError,SyntaxError,RecursionError): return False
    known=set()
    for n in ast.walk(tree):
        if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store):known.add(n.id)
        elif isinstance(n,ast.arg):known.add(n.arg)
        elif isinstance(n,ast.FunctionDef):
            if n.decorator_list:return False
            known.add(n.name)
        elif isinstance(n,ast.alias):known.add(n.asname or n.name)
    for n in ast.walk(tree):
        if isinstance(n,DENY):return False
        if isinstance(n,ast.Attribute) and n.attr not in METHODS|LIB:return False
        if isinstance(n,ast.Import) and any(a.name not in MODULES for a in n.names):return False
        if isinstance(n,ast.ImportFrom) and (n.level or n.module not in MODULES or any(a.name not in LIB for a in n.names)):return False
        if isinstance(n,ast.Name) and (n.id.startswith("__") or n.id not in known|PURE|set(MODULES)|LIB):return False
    return True


def worker(job):
    source=job["src"]
    if not validate(source):return dict(status="invalid",rows=[])
    code=compile(source,"<contest>","exec")
    traced=job["trace"]
    allow={k:getattr(builtins,k) for k in PURE}
    def pure_import(name,*args,**kw):
        if name not in MODULES:raise PermissionError
        return MODULES[name]
    allow["__import__"]=pure_import
    def guard(event,args):
        if event=="open" or event.startswith(("socket.","subprocess.","ctypes.","winreg.","os.")):
            raise PermissionError
    sys.addaudithook(guard)
    rows=[]
    for text in job["inputs"]:
        inp=iter(text.splitlines());out=[];cost=0;last=0;lines=set();edges=set();steps=0
        def get():
            try:return next(inp)
            except StopIteration:raise EOFError
        def emit(*vals,sep=" ",end="\n"):
            nonlocal cost
            fragment=sep.join(map(str,vals))+end;cost+=len(fragment)
            if cost>16000:raise Limit
            out.append(fragment)
        def trace(frame,event,arg):
            nonlocal steps,last
            if event=="line" and frame.f_code.co_filename=="<contest>":
                steps+=1
                if steps>120000:raise Limit
                num=frame.f_lineno;lines.add(num)
                if last:edges.add((last,num))
                last=num
            return trace
        env={"__builtins__":dict(allow,input=get,print=emit)}
        flag="ok"
        try:
            if traced:sys.settrace(trace)
            exec(code,env)
        except BaseException as e:flag=type(e).__name__
        finally:
            if traced:sys.settrace(None)
        rows.append(dict(status=flag,out="".join(out),lines=sorted(lines),edges=sorted(edges)))
    return dict(status="ok",rows=rows)


def sandbox(src,inputs,trace=False):
    import psutil
    env={k:os.environ[k] for k in ("WINDIR","SYSTEMROOT") if k in os.environ}
    proc=subprocess.Popen([sys.executable,"-I","-B",str(Path(__file__).resolve()),"worker"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
    job=json.dumps(dict(src=src,inputs=inputs,trace=trace)).encode()
    child=psutil.Process(proc.pid);start=time.monotonic()
    while True:
        try:
            out,err=proc.communicate(input=job,timeout=.065)
            return json.loads(out) if proc.returncode==0 else dict(status="worker_failure",rows=[])
        except subprocess.TimeoutExpired:job=None
        try:rss=child.memory_info().rss
        except psutil.NoSuchProcess:rss=0
        if time.monotonic()-start>(3 if trace else 8) or rss>190*1024**2:
            proc.kill();proc.communicate();return dict(status="budget",rows=[])


if __name__=="__main__" and sys.argv[1:]==["worker"]:
    print(json.dumps(worker(json.loads(sys.stdin.buffer.read())),ensure_ascii=True))
