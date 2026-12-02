"""Bounded acquisition and structural inspection of the author-provided messages."""
from collections import Counter
import concurrent.futures
import json
import re
import source

def acquire(doc):
    rows, mapping, keys = source.select(doc)
    def get(key):
        try:
            return key, source.read_history(mapping[key])
        except (OSError,ValueError,AssertionError) as err:
            return key, {"error":type(err).__name__}
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return dict(pool.map(get,keys))

def messages(obj):
    return obj["messages"] if isinstance(obj,dict) else obj

def schemas(records):
    roles=Counter()
    shapes=Counter()
    extra=Counter()
    actions=Counter()
    calls=Counter()
    arg_shapes=Counter()
    tool_content=Counter()
    for rec in records.values():
        if isinstance(rec,dict):continue
        for m in messages(rec[0]):
            if not isinstance(m,dict):continue
            role=m.get("role"); ext=m.get("extra") or {}
            roles[role]+=1
            shapes[(role,tuple(sorted(m)))]+=1
            extra[(role,tuple(sorted(ext)))]+=1
            for t in (m.get("tool_calls") or []):
                f=t.get("function") or {}
                calls[f.get("name")]+=1
                a=f.get("arguments")
                try: a=json.loads(a) if isinstance(a,str) else a
                except ValueError: pass
                arg_shapes[(f.get("name"),tuple(sorted(a)) if isinstance(a,dict) else type(a).__name__)]+=1
            for a in ext.get("actions") or []:
                actions[tuple(sorted(a)) if isinstance(a,dict) else type(a).__name__]+=1
            if role in ("tool","user"):
                s=str(m.get("content") or "")
                f=[t for t in ("<returncode>","<output>","<exception>","<observation>","Observation:", "Exit code:", "The command") if t in s[:140]]
                tool_content[(role,tuple(f),type(ext.get("raw_output")).__name__)]+=1
    for v in (roles,shapes,extra,actions,calls,arg_shapes,tool_content):
        print(v.most_common(15))
