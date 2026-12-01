"""Reconstruct strict Read receipts with their first visible excerpt; check against frozen R64 episodes."""
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
R64 = HERE.parents[1] / "graph_memory_round64/trace_read"
sys.path.insert(0,str(R64))
from extract import checkout, file_text


def message_text(value):
    if isinstance(value, list):
        return "\n".join(z.get("text","") for z in value if isinstance(z,dict) and z.get("type") == "text")
    return value if isinstance(value,str) else ""


def extract(raw):
    groups, receipts = defaultdict(list), defaultdict(list)
    unique_ids = Counter()
    boundaries = []
    for pos,line in enumerate(raw.splitlines()):
        try:
            row = json.loads(line)
        except (ValueError,TypeError):
            boundaries.append((pos,None,None))
            continue
        if row.get("isSidechain"):
            continue
        msg = row.get("message") or {}
        blocks = msg.get("content")
        if not isinstance(blocks,list):
            continue
        for z in blocks:
            if not isinstance(z,dict):
                continue
            if row.get("type")=="assistant" and z.get("type")=="tool_use":
                mid = msg.get("id")
                tid = z.get("id")
                path = checkout((z.get("input") or {}).get("file_path")) if z.get("name")=="Read" else None
                unique_ids[tid] += 1
                groups[mid or f"anonymous:{pos}"].append((pos,tid,path,bool(mid)))
            elif row.get("type")=="user" and z.get("type")=="tool_result":
                receipts[z.get("tool_use_id")].append((pos,bool(z.get("is_error")),z.get("content")))
    intervals = []
    for group in groups.values():
        hits = [v for v in group if v[2]]
        ok = True
        end = group[-1][0]
        for start,tid,_,has_mid in group:
            outs = receipts[tid]
            if tid and unique_ids[tid]==1 and has_mid and len(outs)==1 and outs[0][0]>start:
                end = max(end,outs[0][0])
            else:
                end = pos+1
                ok = False
        path,body = None,None
        if hits and len(group)==1 and ok:
            _,tid,path,_ = hits[0]
            _,bad,body = receipts[tid][0]
            if bad or not file_text(body):
                path,body = None,None
        barrier = bool(hits) and (len(group)>1 or not ok)
        intervals.append((group[0][0],end,bool(hits),barrier,path,body))
    clusters = []
    for z in sorted(intervals,key=lambda g:g[0]):
        if not clusters or z[0] > clusters[-1][0]:
            clusters.append([z[1],[z]])
        else:
            clusters[-1][0] = max(clusters[-1][0],z[1])
            clusters[-1][1].append(z)
    events = list(boundaries)
    for _,cluster in clusters:
        first = cluster[0]
        if (len(cluster)>1 and any(z[2] for z in cluster)) or (len(cluster)==1 and first[3]):
            events.append((first[0],None,None))
        elif len(cluster)==1 and first[4]:
            events.append((first[0],first[4],message_text(first[5])))
    runs, run = [], []
    for _,path,txt in sorted(events,key=lambda z:z[0]):
        if path is None:
            if run:
                runs.append(run)
                run = []
        elif not run or run[-1][0] != path:
            run.append((path,txt))
    if run:
        runs.append(run)
    return runs


def assert_r64(runs,ref):
    ids = {}
    actual = [[ids.setdefault(path,len(ids)) for path,_ in run] for run in runs]
    assert actual == ref["episodes"], ref["session"]
    return ids


def frozen_r64():
    from catalog import digest
    raw = (R64/"sequences.json.gz").read_bytes()
    assert digest(raw)=="0d7c177c07a19d9a4a9976789393042645840fd157cc3f586a3968c4d80226c8"
    return {r["session"]:r for r in json.loads(gzip.decompress(raw))}
