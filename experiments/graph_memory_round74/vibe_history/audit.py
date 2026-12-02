"""Independently replay ordered evidence, scopes, coverage, and static counterexamples."""
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys
import source
import project

def check_synthetic():
    def pair(idx,cmd,raw,rc=0):
        id_=f"t{idx}"
        return [dict(role="assistant",tool_calls=[dict(id=id_,function=dict(name="bash",arguments=json.dumps({"command":cmd})))]),
                dict(role="tool",tool_call_id=id_,extra=dict(returncode=rc,raw_output=raw))]
    filename="pkg/thing.py"
    gitline=f"diff --git a/{filename} b/{filename}\n"
    search=("cd /testbed && find . -name '*.py'",f"./{filename}\n",0)
    edit=("cd /testbed && python - <<'PY'\nfrom pathlib import Path\nPath('pkg/thing.py').write_text('new')\nPY","",0)
    ok=("cd /testbed && python -m pytest -q","2 passed in 1.0s",0)
    def trial(actions,patch=gitline):
        messages=[]
        for i,(command,result,code) in enumerate(actions):
            messages.extend(pair(i,command,result,code))
        messages.append(dict(role="exit",extra={"exit_status":"Submitted","submission":patch}))
        return project.project("owner__repo-1",({"messages":messages},"synthetic"))["chain"]
    assert trial([search,edit,ok])==[project.pseudonym("owner__repo",filename)]
    wrong=[
        [search,ok,edit],[edit,search,ok],[search,edit,("cd /tmp && pytest","2 passed in 1s",0)],
        [search,edit,("cd /testbed && pytest","2 passed in 1s",1)],
        [search,edit,("cd /testbed && npm test","",0)],
        [search,edit,("cd /testbed && go test ./...","? lib [no test files]",0)],
        [search,edit,("cd /testbed && python -m unittest","Ran 0 tests in 0.0s\nOK",0)],
        [search,edit,("cd /testbed && pytest --setup-plan","1 passed in 2s",0)],
        [search,edit,("cd /testbed && echo pytest","2 passed in 2s",0)],
        [("cd /testbed && grep -h -n x a.py","pkg/thing.py:18:here",0),edit,ok],
        [("cd /testbed && find . | cut -c 3-","pkg/thing.py",0),edit,ok],
        [search,("cd /testbed && sed -i 's/a/b/' pkg/other.py | cat pkg/thing.py","",0),ok],
        [search,("cd /testbed && sed -i 's/a/b/' pkg/other.py;cat pkg/thing.py","",0),ok],
        [search,("cd /testbed && apply_patch || true <<'PATCH'\n*** Update File: pkg/thing.py\nPATCH","",0),ok],
        [("cd /testbed && find . -name '*.py'","/testbed/pkg/thing.py",0),edit,ok],
        [("cd /testbed && find . -name '*.py'","../pkg/thing.py",0),edit,ok],
        [("cd /testbed && find . -name '*.py'","pkg/other.py",0),edit,ok],
    ]
    assert all(not trial(actions) for actions in wrong)
    assert not trial([search,edit,ok],patch="")
    assert project.has_test_result("Ran 2 tests in 0.13s\nOK")
    return len(wrong)+3

def audit():
    all_data=source.stored("all-projections.json.gz")
    report=json.loads((source.HERE/"results.json").read_text())
    manifest=source.stored("manifest.json.gz")
    for record in all_data.values():
        if "error" in record:continue
        parsed=defaultdict(lambda:defaultdict(list))
        checks=[]
        for i,typ,names in record["events"]:
            if typ=="t":
                checks.append(i)
            for path in names:
                parsed[path][typ].append(i)
        exact={path for path,h in parsed.items() if h["s"] and any(min(h["s"])<edit<lastcheck for edit in h["w"] for lastcheck in checks)}
        assert sorted(exact)==record["chain"]
    target_ids={t.casefold() for repo,t in manifest["targets"]}
    cards=defaultdict(list)
    for path,size,_,_ in manifest["items"]:
        _,lang,key,history,_=path.split("/")
        if history.casefold() not in target_ids:
            cards[key.casefold()].append((source.numeric_id(history),history,size,path))
    near={}
    prior={}
    for repo,target in manifest["targets"]:
        prior[target]=[k for n,k,_,_ in sorted(cards[repo.replace("/","__").casefold()],reverse=True) if n<source.numeric_id(target)]
        near[target]=prior[target][:2]
    selected=set(k for arr in near.values() for k in arr)
    chosen=set()
    used=0
    cand=sorted((r for arr in cards.values() for r in arr if r[1] in selected and r[2]<=512*1024),key=lambda r:source.sha(("vibe74/"+r[3]).encode()))
    for _,k,size,_ in cand:
        if used+size<=24*1024*1024:
            chosen.add(k);used+=size
    for name,pool in (("primary",{t:[k for k in arr if k in chosen] for t,arr in near.items()}),("secondary",prior)):
        for mode in ("submitted","chain"):
            result=source.stored(f"{name}-{mode}.json.gz")
            for t,arr in pool.items():
                usable=[k for k in arr if k in all_data and "error" not in all_data[k]]
                # Independent pairwise unions compared against main file-to-source posting method.
                shared=set()
                for a,b in combinations(usable,2):
                    shared.update(set(all_data[a][mode])&set(all_data[b][mode]))
                n,with_any,amount,witness=result[t]
                assert (n,with_any,amount)==(len(usable),sum(bool(all_data[k][mode]) for k in usable),len(shared))
                if witness:
                    p,a,b=witness
                    assert p in shared and a!=b and a in usable and b in usable
                    assert p in all_data[a][mode] and p in all_data[b][mode]
                else: assert not shared
            assert sum(v[2]>0 for v in result.values())==report[name]["signals"][mode]["targets_with_shared_file"]
    versions={"parser":source.sha((source.HERE/"project.py").read_bytes()),
              "original":source.sha((source.HERE/"project_v1.py").read_bytes()),"manifest":source.sha((source.HERE/"manifest.json.gz").read_bytes())}
    for name in ("PROTOCOL_RU.md","FULL_PROTOCOL_RU.md","PARSER_AMENDMENT_RU.md"):
        versions[name]=source.sha((source.HERE/name).read_bytes())
    # Post-hoc bridge: remove the primary byte cap alone while retaining its nearest-two selection.
    bridge=Counter()
    bridge["targets"]=len(near)
    for arr in near.values():
        good=[all_data[k] for k in arr if k in all_data and "error" not in all_data[k]]
        if len(good)==2:
            bridge["two_observed"]+=1
            for label in ("chain","submitted"):
                bridge[label+"_both_had_paths"]+=int(all(bool(v[label]) for v in good))
                bridge[label+"_intersection"]+=int(bool(set(good[0][label]).intersection(good[1][label])))
    return dict(synthetic=check_synthetic(),real_file_scopes_checked=111*2*2,histories_audited=len(all_data),versions=versions,posthoc_nearest_two_without_small_caps=bridge)

if __name__=="__main__":
    obj=audit()
    path=source.HERE/"audit.json"
    if "--verify" in sys.argv:
        assert json.loads(path.read_text())==obj
    else:
        path.write_text(json.dumps(obj,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(obj)
