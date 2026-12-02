"""Select independent task-level windows without action labels or timing measurements."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
R72 = ROUND.parent / "graph_memory_round72"
sys.path.insert(0, str(R72))
from io72 import read, save

FILES = [
    ("moatless", "actions", R72 / "actions/observations.json.gz"),
    ("moatless", "registers", R72 / "registers/sources.json.gz"),
    ("moatless", "online", ROUND / "online/trees.json.gz"),
    ("codestory", "leader", R72 / "leader/sources.json.gz"),
]
EXTRACTORS = [R72 / "native/extract.py", R72 / "native/alt_extract.py",
              R72 / "leader/project_lead.py", R72 / "actions/project.py"]
BANDS = ("2–4", "5–8", "9–12", "13–16")


def digest(text):
    return sha256(text.encode()).hexdigest()


def band(g):
    if g < 2:
        return None
    return BANDS[0 if g <= 4 else 1 if g <= 8 else 2 if g <= 12 else 3]


def sequences(source, family):
    if family == "codestory":
        for sec, s in enumerate(source["sections"]):
            if not s["align"]:
                continue
            nodes = {n["id"]: n for n in s["nodes"]}
            hist = []
            for pos, index in enumerate(s["first"]):
                n = nodes[index]
                assert n["fully_observed"] and (not pos or n["parent"] == s["first"][pos-1])
                if n["fs"]:
                    hist.append(tuple(n["fs"]))
                yield sec, index, list(hist)
        return
    nodes = {v["id"]: v for v in source["nodes"]}
    by = defaultdict(list)
    for n in nodes.values():
        by[n["parent"]].append(n["id"])
    if len(by[None]) != 1:
        return
    stack = [(by[None][0], [])]
    visited = set()
    while stack:
        index, prev = stack.pop()
        assert index not in visited
        visited.add(index)
        node = nodes[index]
        hist = prev + [tuple(node["fs"])] if node["fs"] else prev
        yield 0, index, hist
        stack.extend((j, hist) for j in by[index])
    assert len(visited) == len(nodes)


def select():
    old_sets = {k: {r["task"] for r in read(ROUND / folder)}
                for k, folder in (("bitmap", "bitmap/roster.json.gz"), ("position", "position/timing-panel.json.gz"))}
    previous, panels, all_rows, stat = set(), [], [], defaultdict(Counter)
    provenance = {}
    for family, label, file in FILES:
        sources = read(file)
        for src in sources:
            sid = src["id"]
            group = stat[label]
            group["archive_objects"] += 1
            if sid in previous:
                group["duplicate_issues"] += 1
                continue
            previous.add(sid)
            group["unique_issues"] += 1
            if family == "moatless":
                fields = {k:v for k,v in src["stats"].items() if k in ("native_ranked_state","search_nodes","search_results_structured") or k.startswith("source_")}
                for k, v in fields.items():
                    group[k] += v
            else:
                for k in ("search_attempts", "search_with_supported_files"):
                    group[k] += src["stats"].get(k, 0)
                group["sections"] += len(src["sections"])
                group["aligned_sections"] += sum(bool(s["align"]) for s in src["sections"])
            best, chosen, raw = None, [], 0
            for sec, index, path in sequences(src, family):
                assert all(len(set(r)) == len(r) and all(type(p) is int for p in r) for r in path)
                unique = list(dict.fromkeys(path))
                raw = max(raw, len(path))
                tie = digest(f"{sid}|{sec}|{index}")
                key = (-len(unique), tie)
                if best is None or key < best:
                    best, chosen = key, unique
            tail = chosen[-17:]
            g, b = max(0, len(tail)-1), band(len(tail)-1)
            files = sorted({f for row in tail for f in row})
            n = sum(map(len, tail))
            historical_id = digest("swe-rebench-r71/task/" + sid)[:20]
            overlap = [k for k,ids in old_sets.items() if historical_id in ids]
            reason = ("old_timing_issue" if overlap else "too_short" if b is None
                      else "size_guard" if len(files)>96 or n>512 else "eligible")
            group[reason] += 1
            if chosen:
                group["issues_with_nonempty_search"] += 1
            rosterkey = digest("R73-bitmap-external|" + sid)
            item = dict(task=rosterkey, family=family, panel=label, band=b,
                        raw_max=raw, distinct_max=len(chosen), selected_h=len(tail), g=g,
                        entries=n, files=len(files), reason=reason, overlap=overlap)
            all_rows.append(item)
            if reason == "eligible":
                alias = {p:i+1 for i,p in enumerate(files)}
                panels.append(dict(**item, events=[(len(row), [alias[p] for p in row]) for row in tail]))
        provenance[str(file.relative_to(ROUND.parent)).replace("\\","/")] = sha256(file.read_bytes()).hexdigest()
    roster = []
    for family in ("moatless","codestory"):
        for b in BANDS:
            possible = [r for r in panels if r["family"] == family and r["band"] == b]
            rows = sorted(possible, key=lambda x:x["task"])[:4]
            roster.extend(rows)
    deficit = any(sum(r["family"]==fam and r["band"]==b for r in roster)<4
                  for fam in ("moatless","codestory") for b in BANDS[2:])
    if deficit:
        rng = Random(73081)
        history = []
        while len(history)<20:
            row = rng.sample(range(1,9),4)
            if row not in history:
                history.append(row)
        for h in (16,18,20):
            rows = history[:h]
            roster.append(dict(task=f"sim-H{h}",family="synthetic",panel="simulation",band=f"H{h}",
                               g=h-1,events=[(4,row) for row in rows],entries=4*h,
                               files=len({p for r in rows for p in r})))
    for f in EXTRACTORS:
        provenance[str(f.relative_to(ROUND.parent)).replace("\\","/")]=sha256(f.read_bytes()).hexdigest()
    header = dict(by_archive={k:dict(v) for k,v in stat.items()}, sources=provenance,
                  unique=len(previous), timing_old={k:len(v) for k,v in old_sets.items()},
                  selected_real=sum(r["family"]!="synthetic" for r in roster), synthetic=deficit)
    return header, all_rows, roster


if __name__ == "__main__":
    header, rows, roster=select()
    verify="--verify" in sys.argv
    for name,obj in (("sources.json",header),("coverage.json.gz",rows),("roster.json.gz",roster)):
        save(HERE/name,obj,verify)
    print(header["by_archive"])
    print("roster",[(r["family"],r["g"],r["files"]) for r in roster])

