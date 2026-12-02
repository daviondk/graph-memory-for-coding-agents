"""Join pre-target scopes and audit the evidence projection. No ground truth is loaded."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from pathlib import Path
import json
import re
import sys

import source
from project import project

FULL_CAP=64_000_000

def scopes(doc):
    by_repo=defaultdict(list)
    for path,*other in doc["items"]:
        _,lang,repo,key,name=path.split("/")
        by_repo[repo.casefold()].append(key)
    targets={k.casefold() for repo,k in doc["targets"]}
    full={}
    for repo,target in doc["targets"]:
        prior=sorted((k for k in by_repo[repo.replace("/","__").casefold()] if source.numeric_id(k)<source.numeric_id(target)),key=source.numeric_id,reverse=True)
        allowed=[k for k in prior if k.casefold() not in targets]
        assert all(k.casefold() not in targets and source.numeric_id(k)<source.numeric_id(target) for k in allowed)
        full[target]=allowed
    return full

def project_source(doc):
    rows,mapping,retained=source.select(doc)
    universe=set(k for arr in scopes(doc).values() for k in arr)
    collected={}
    for i,k in enumerate(sorted(universe)):
        item=mapping[k]
        if item[1]>FULL_CAP:
            collected[k]={"error":"author_size_cap"}
            continue
        try:
            pair=source.read_history(item,FULL_CAP,offline=True)
            data=project(k,pair)
            del pair
        except (OSError,ValueError,TypeError,KeyError,AttributeError,AssertionError) as err:
            data={"error":type(err).__name__}
        collected[k]=data
    return collected

def verify_sequence(r):
    # Independent chronology using sets and ordered transitions without future paths.
    marked=set()
    changed=set()
    finished=set()
    assert r["events"]==sorted(r["events"],key=lambda x:x[0])
    for step,kind,paths in r["events"]:
        assert all(re.fullmatch(r"[a-f0-9]{20}",p) for p in paths)
        if kind=="s":
            marked.update(paths)
        elif kind=="w":
            changed.update(marked.intersection(paths))
        else:
            assert kind=="t" and not paths
            finished.update(changed)
    assert sorted(finished)==r["chain"]
    assert finished.issubset(r["submitted"])
    counts=r["counts"]
    assert counts.get("calls",0)==sum(counts.get(k,0) for k in ("parallel_calls","unmatched_or_nonadjacent","unparseable","paired_singleton"))
    assert counts.get("paired_singleton",0)==counts.get("exceptions_or_nonzero",0)+counts.get("successful_singleton",0)

def summarize_panel(name,chosen,mapping,projection,within_budget=None):
    union={k for group in chosen.values() for k in group}
    active=union if within_budget is None else union.intersection(within_budget)
    present={k for k in active if k in projection and "error" not in projection[k]}
    errors=Counter(projection.get(k,{"error":"missing"})["error"] for k in active-present)
    count=Counter()
    role=Counter()
    for k in present:
        verify_sequence(projection[k])
        count.update(projection[k]["counts"])
        role.update(projection[k]["roles"])
    report={}
    for label in ("chain","submitted"):
        task={}
        unique_pairs=set()
        repo_ids=set()
        all_shared=set()
        for target,keys in sorted(chosen.items()):
            used=[k for k in keys if k in present]
            listing=defaultdict(list)
            for k in used:
                for path in projection[k][label]:
                    listing[path].append(k)
            shared={p:v for p,v in listing.items() if len(v)>=2}
            for p,owners in shared.items():
                from itertools import combinations
                unique_pairs.update(tuple(sorted(x)) for x in combinations(owners,2))
                all_shared.add(p)
                repo_ids.add(target.rsplit("-",1)[0].casefold())
            witness=None
            if shared:
                token=min(shared)
                newer,older=shared[token][:2]
                witness=[token,newer,older]
            task[target]=[len(used),sum(bool(projection[k][label]) for k in used),len(shared),witness]
        report[label]=dict(sessions_with_any=sum(bool(projection[k][label]) for k in present),
                           tasks_with_any=sum(v[1]>=1 for v in task.values()),tasks_with_two_sessions_having_any=sum(v[1]>=2 for v in task.values()),
                           targets_with_shared_file=sum(v[2]>0 for v in task.values()),
                           repos_with_shared_file=len(repo_ids),distinct_shared_file_tokens=len(all_shared),
                           unique_session_pairs=len(unique_pairs),per_target=task)
    return dict(name=name,targets=len(chosen),targets_with_two_selected=sum(len(v)>=2 for v in chosen.values()),
                targets_with_two_physically_read=sum(sum(k in present for k in v)>=2 for v in chosen.values()),
                unique_selected_before_limits=len(union),unique_admitted=len(active),unique_read=len(present),
                source_bytes=sum(mapping[k][1] for k in present),unavailable=dict(errors),roles=dict(role),actions=dict(count),
                sessions_per_stage={stage:sum(projection[k]["counts"].get(stage,0)>0 for k in present) for stage in ("paired_singleton","successful_search","search_with_paths","witnessed_change","successful_test")},
                signals=report)

def calculate(doc,small,full):
    rows,mapping,admitted=source.select(doc)
    all_scopes=scopes(doc)
    assert all(v["chosen"]==all_scopes[t][:2] for t,v in rows.items())
    size_excluded={k for keys in all_scopes.values() for k in keys if mapping[k][1]>FULL_CAP}
    for k in set(small)&set(full):
        assert small[k]==full[k]
    s=summarize_panel("nearest_two_budgeted",{t:v["chosen"] for t,v in rows.items()},mapping,small,set(admitted))
    f=summarize_panel("all_prior_local",all_scopes,mapping,full)
    un={k for a in all_scopes.values() for k in a}
    original={r[0].split("/")[3] for r in doc["items"] if any(r[0].split("/")[2].casefold()==repo.replace("/","__").casefold() and source.numeric_id(r[0].split("/")[3])<source.numeric_id(t) for repo,t in doc["targets"])}
    preliminary=set(k for r in rows.values() for k in r["chosen"])
    return dict(revision=doc["revision"],manifest_files=len(doc["items"]),target_count=len(rows),target_repos=len({r["repo"] for r in rows.values()}),
                potential_unique_before_target_exclusion=len(original),unique_after_target_exclusion=len(un),removed_target_history=len(original-un),
                target_prior_links_before_exclusion=sum(r["prior"] for r in rows.values()),target_prior_links_removed=sum(r["removed_target_ids"] for r in rows.values()),target_prior_links_after=sum(map(len,all_scopes.values())),
                nearest_above_size_cap=sum(mapping[k][1]>source.FILE_LIMIT for k in preliminary),
                nearest_remaining_over_total_budget=len(preliminary-set(admitted))-sum(mapping[k][1]>source.FILE_LIMIT for k in preliminary),
                full_above_size_cap=len(size_excluded),primary=s,secondary=f)

def save_or_check(name,obj,verify):
    f=source.HERE/name
    if verify:
        assert source.stored(name)==obj if name.endswith(".gz") else json.loads(f.read_text())==obj
    else:
        if name.endswith(".gz"):
            f.write_bytes(source.compress(obj))
        else:
            f.write_text(json.dumps(obj,indent=2,sort_keys=True)+"\n",encoding="utf-8")

def main():
    parser=ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--sources",action="store_true",help="Reparse the pinned local corpus, without network")
    parser.add_argument("--refresh-manifest",action="store_true",help="Refetch pinned tree metadata and verify the target table")
    opt=parser.parse_args()
    doc=source.stored("manifest.json.gz")
    if opt.refresh_manifest:
        assert source.compress(source.manifest())==source.compress(doc)
    if opt.sources or not opt.verify:
        full=project_source(doc)
        save_or_check("all-projections.json.gz",full,opt.verify)
        rows,mapping,admitted=source.select(doc)
        # Re-read the same selected source with the smaller size and membership contract.
        small={}
        for k in admitted:
            try: small[k]=project(k,source.read_history(mapping[k],offline=True))
            except (OSError,ValueError,TypeError,KeyError,AttributeError,AssertionError) as err:small[k]={"error":type(err).__name__}
        assert small=={k:full[k] for k in admitted}
    else:
        rows,mapping,admitted=source.select(doc)
        full=source.stored("all-projections.json.gz")
        small={k:full[k] for k in admitted}
    summary=calculate(doc,small,full)
    for panel in ("primary","secondary"):
        for signal,value in summary[panel]["signals"].items():
            per=value.pop("per_target")
            save_or_check(f"{panel}-{signal}.json.gz",per,opt.verify)
    save_or_check("results.json",summary,opt.verify)
    for panel in ("primary","secondary"):
        r=summary[panel]
        print(panel,r["unique_read"],r["targets_with_two_physically_read"],[(k,x["sessions_with_any"],x["targets_with_shared_file"]) for k,x in r["signals"].items()])

if __name__=="__main__":
    main()
