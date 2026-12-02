"""Causal first-landmark selection. Only observed search results and ancestral links are used."""
from collections import Counter,defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1];R73=EXP/"graph_memory_round73"
sys.path.insert(0,str(R73/"bitmap_external"))
from cohort_external import FILES
LANDMARKS=(3,5,9,13,17)
def digest(s):return sha256(s.encode() if isinstance(s,str) else s).hexdigest()
def load(path):
    path=Path(path);raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)
def save(name,v,verify=False):
    data=json.dumps(v,ensure_ascii=True,sort_keys=True,indent=None if name.endswith(".gz") else 2).encode()
    file=HERE/name
    if name.endswith(".gz"):
        if verify:assert gzip.decompress(file.read_bytes())==data,name
        else:file.write_bytes(gzip.compress(data,mtime=0))
    else:
        data+=b"\n"
        if verify:assert file.read_bytes()==data,name
        else:file.write_bytes(data)
def paths(src,fam):
    if fam=="codestory":
        for sec,s in enumerate(src["sections"]):
            if not s["align"]:continue
            nodes={v["id"]:v for v in s["nodes"]};hist=[]
            for pos,index in enumerate(s["first"]):
                n=nodes[index];assert n["fully_observed"] and (not pos or n["parent"]==s["first"][pos-1])
                row=tuple(n["fs"])
                if row and row not in hist:hist.append(row)
                yield sec,index,hist
    else:
        nodes={v["id"]:v for v in src["nodes"]};done={}
        def ancestral(i):
            if i is None:return []
            if i in done:return done[i]
            n=nodes[i];history=ancestral(n["parent"]);event=tuple(n["fs"])
            result=history+[event] if event and event not in history else history
            done[i]=result;return result
        for n in src["nodes"]:yield 0,n["id"],ancestral(n["id"])
def select():
    frozen=load(R73/"bitmap_external/sources.json")["sources"]
    prior=load(R73/"bitmap_external/roster.json.gz")
    old={w["task"] for w in prior if w["family"] in ("moatless","codestory")}
    claude={r["task"] for r in load(HERE.parent/"rivals/all-queries.json.gz")}
    assert len(claude)==108
    old_issues=defaultdict(set);source_issues=defaultdict(set)
    totals=defaultdict(Counter);raws=defaultdict(set);queries=[];used_ids=set();releases=defaultdict(set)
    for fam,part,filename in FILES:
        assert digest(filename.read_bytes())==frozen[filename.relative_to(EXP).as_posix()]
        for obj in load(filename):
            issue=obj["id"];repo=obj["repo"];stats=totals[fam];stats["source_records"]+=1
            raw=obj.get("raw_sha256") or obj["sha"]
            assert isinstance(raw,str)
            raws[fam].add(raw);source_issues[fam].add(issue)
            if issue in used_ids:stats["deduplicated"]+=1;continue
            used_ids.add(issue);visited=set()
            release=obj.get("release") or "R72/leader:CodeStory"
            releases[fam].add(release)
            for section,node,chain in paths(obj,fam):
                depth=len(chain)
                if depth not in LANDMARKS or depth in visited:continue
                visited.add(depth)
                rows=chain[:depth];files=set().union(*map(set,rows))
                assert all(row and len(row)==len(set(row)) for row in rows) and all(type(p) is int for p in files)
                if len(files)>96 or sum(map(len,rows))>512:
                    stats["size_skips"]+=1;continue
                target=min(files,key=lambda p:digest(f"R75-transfer|{fam}|{issue}|{depth}|{p}"))
                k=digest(f"R75-transfer|{fam}|{issue}|{depth}")
                archive_target=digest("swe-rebench-r71/task/"+issue)[:20]
                is_old=digest("R73-bitmap-external|"+issue) in old
                if is_old:old_issues[fam].add(issue)
                queries.append(dict(key=k,family=fam,task=issue,repo=repo,source=part,source_sha=raw,section=section,node=node,
                  H=depth,target=target,events=[[len(row),list(row)] for row in rows],fixed=1<<(depth-1),
                  groups=[1<<i for i in range(depth-1)],known_issue_R73_external=is_old,
                  issue_overlap_Claude=archive_target in claude))
    design={}
    for fam in ("moatless","codestory"):
        q=[v for v in queries if v["family"]==fam];per=Counter(r["task"] for r in q)
        design[fam]=dict(source=dict(totals[fam]),all_source_issues=len(source_issues[fam]),distinct_raw_sha=len(raws[fam]),
                selected=len(q),tasks=len(per),repos=len({r["repo"] for r in q}),landmarks=dict(Counter(r["H"] for r in q)),
                maximum_windows_per_task=max(per.values()),prior_R73_physical_task_overlap=len(old_issues[fam]),
                prior_Claude_issue_overlap=len({r["task"] for r in q if r["issue_overlap_Claude"]}),
                releases=sorted(releases[fam]))
    return sorted(queries,key=lambda w:(w["family"],w["key"])),dict(families=design,
      original_issue_overlap_external_families=len(source_issues["moatless"]&source_issues["codestory"]),
      original_raw_sha_overlap_external_families=len(raws["moatless"]&raws["codestory"]),
      selected_issue_overlap_external_families=len({v["task"] for v in queries if v["family"]=="moatless"}&
                                                  {v["task"] for v in queries if v["family"]=="codestory"}))
if __name__=="__main__":
    rows,meta=select();verify="--verify" in sys.argv
    save("roster.json.gz",rows,verify);save("cohort.json",meta,verify)
    print(meta)
