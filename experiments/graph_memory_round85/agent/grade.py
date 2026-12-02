"""Grade sealed edits with isolated native pytest or independently replay the receipts."""
import argparse
from collections import Counter
import gzip
import json
import math
from pathlib import PurePosixPath
import subprocess
from source import ARM,FILES,HERE,TASKS,apply,git,h,read,store
import base64

IMAGE="sha256:8b370634e78960e014e6b011059afd6e40511b158e66ee2994230c4e457e233a"
SAFE_TEST_PREFIX={"more-itertools":("test_more","test_recipes"),"boltons":("test_dictutils","test_iterutils","test_setutils","test_listutils","test_timeutils"),
                  "toolz":("test_itertoolz","test_recipes",)}
def get_text(task,rev,path):
    return git(task,"show",rev+":"+path).decode("utf-8-sig")

def safe_module(task,path):
    p=PurePosixPath(path)
    package,allowed=FILES[task["repo"]]
    if p.parts[0]!=package or p.suffix!=".py" or "tests" in p.parts or "test" in p.parts or p.name.startswith("test_"):
        return False
    if task["repo"]=="boltons":
        return len(p.parts)==2 and p.stem in (allowed+" __init__").split()
    if task["repo"]=="toolz":
        return (len(p.parts)==2 and p.stem in set((allowed+" _version _signatures").split())) or (len(p.parts)==3 and p.parts[1] in ("curried","sandbox") and p.stem in ("__init__","core","operator","parallel","exceptions"))
    return len(p.parts)==2 or (len(p.parts)==3 and p.parts[1]=="_core")

def materials(t,r):
    assert git(t,"rev-parse",t["target"]+"^1").decode().strip()==t["parent"]
    changed=git(t,"diff","--name-only",t["parent"],t["target"]).decode().splitlines()
    def testname(k):
        p=PurePosixPath(k)
        return p.suffix==".py" and (p.stem.startswith("test_") or p.stem.endswith("_test"))
    tests=[k for k in changed if testname(k)]
    if not tests:
        return None,dict(changed=changed,reason="no changed author Python test modules")
    if any(not PurePosixPath(k).stem.startswith(SAFE_TEST_PREFIX[t["repo"]]) for k in tests):
        return None,dict(changed=changed,reason="changed test module outside registered collection API scope")
    names={rev:git(t,"ls-tree","-r","--name-only",rev).decode().splitlines() for rev in (t["parent"],t["target"])}
    def tree(rev):
        return {k:get_text(t,rev,k) for k in names[rev] if safe_module(t,k)}
    base=tree(t["parent"])
    fixed=tree(t["target"])
    # The candidate is tested with exactly the same parent file universe as the Qwen stage.
    assert all(h(base[k])==v for k,v in r["source_sha"].items())
    assert set(base)<=set(fixed), "deleted production modules require isolated full fixed tree"
    needed=set(tests)
    for k in tests:
        for directory in PurePosixPath(k).parents:
            if str(directory)!=".":
                needed.add(str(directory/"__init__.py"))
            needed.add(str(directory/"conftest.py"))
        # A changed test module may import helpers or sibling collection tests.
        # Only the explicitly changed module names are handed to pytest.
        parent=PurePosixPath(k).parent
        for path in names[t["target"]]:
            pp=PurePosixPath(path)
            if pp.parent==parent and pp.suffix==".py" and (t["repo"] in ("toolz","more-itertools") or pp.stem in ("helpers","common","utils","testutils")):
                needed.add(path)
    test_sources={k:get_text(t,t["target"],k) for k in sorted(needed) if k in names[t["target"]]}
    versions={"parent":{},"author":{k:s for k,s in fixed.items() if s!=base.get(k)}}
    signature={h(b"{}"):"parent"}
    mapping={}
    for arm in ARM:
        patch=apply(base,r["arms"][arm]["edits"])
        digest=h(json.dumps(patch,sort_keys=True).encode())
        name=signature.setdefault(digest,arm)
        if name not in versions:
            versions[name]=patch
        mapping[arm]=name
    send=dict(runner=(HERE/"native.py").read_text("utf-8"),base=base,versions=versions,test_sources=test_sources,test_paths=tests)
    metadata=dict(changed=changed,tests=tests,author_paths=sorted(k for k in changed if safe_module(t,k)),mapping=mapping,
                  test_sha={k:h(s) for k,s in test_sources.items()},payload_sha=h(json.dumps(send,sort_keys=True)))
    return send,metadata

def checked_seal():
    seal=read("seal.json")
    assert all(h((HERE/f).read_bytes())==v for f,v in seal["files"].items())

def run(retry_collection=False):
    checked_seal()
    if retry_collection:
        outputs=read("native.json.gz")
        prior={k:v for k,v in outputs.items() if all(not v['runs'][arm]['nodes'] and v['runs'][arm]['collection'] for arm in ('parent','author'))}
        assert prior, "no failed collection to retry"
        store("collection-first.json.gz",prior,(HERE/"collection-first.json.gz").exists())
        outputs={k:v for k,v in outputs.items() if k not in prior}
    else:
        assert not (HERE/"native.json.gz").exists()
        outputs=read(".native.json.gz") if (HERE/".native.json.gz").exists() else {}
    for t,r in zip(TASKS,read("trajectories.json.gz")):
        name=t["id"]
        if name in outputs:
            continue
        send,meta=materials(t,r)
        if send:
            cmd=["docker","run","--rm","-i","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges",
               "--user","65534:65534","--pids-limit","96","--memory","800m","--cpus","2","--tmpfs","/work:rw,nosuid,nodev,size=150m,mode=1777",
               "--tmpfs","/tmp:rw,nosuid,nodev,size=32m,mode=1777","-w","/work","-e","PYTHONDONTWRITEBYTECODE=1","--entrypoint","python",
               IMAGE,"-c",send["runner"]]
            response=subprocess.run(cmd,input=gzip.compress(json.dumps(send).encode()),capture_output=True,timeout=820)
            if response.returncode:
                raise RuntimeError(response.stderr[-1800:])
            marker=b"R85_NATIVE_RESULT "
            assert marker in response.stdout
            runs=json.loads(gzip.decompress(base64.b64decode(response.stdout.split(marker)[-1].strip())))
            meta["runs"]=runs
        outputs[name]=meta
        store(".native.json.gz",outputs)
        print(name, {k:(len(v.get("nodes",[])),Counter(v.get("states",{}).values()),v.get("collection",[])[:1]) for k,v in meta.get("runs",{}).items()},
              meta.get("reason",""),flush=True)
    store("native.json.gz",outputs)
    (HERE/".native.json.gz").unlink()
    store("results.json",summarize(outputs))
    verify()

def task_grade(t,r,m):
    arms=r["arms"]
    out=dict(repo=t["repo"],valid=False,history_diff=r["memory"]["Latest"]!=r["memory"]["History"],
        located={a:bool(set(m.get("author_paths",[]))&{k.split(":")[0] for k in v["windows"]}) for a,v in arms.items()},
        patch={a:v["status"] for a,v in arms.items()},second={a:v["second"] for a,v in arms.items()})
    if "reason" in m:
        out["reason"]=m["reason"]
        return out
    runs=m["runs"]
    def complete(v):
        return not v.get("error") and not v["collection"] and v["exit"] in (0,1) and v["nodes"] and len(v["nodes"])==len(set(v["nodes"])) and set(v["nodes"])==set(v["states"])
    base,author=runs["parent"],runs["author"]
    if not complete(base) or not complete(author) or set(base["nodes"])!=set(author["nodes"]):
        out["reason"]="base or author failed to collect or fully evaluate identical author tests"
        return out
    fixed={k for k,z in author["states"].items() if z=="passed"}
    fail={k for k in fixed if base["states"][k]=="failed"}
    pass0={k for k in fixed if base["states"][k]=="passed"}
    out.update(collected=len(fixed),nodes=len(base["nodes"]),fail_to_pass=sorted(fail),pass_to_pass=len(pass0))
    if not fail:
        out["reason"]="no independently validated fail-to-pass test"
        return out
    out["valid"]=True
    out["resolved"]={}
    out["f2p_passed"]={}
    out["regressions"]={}
    for a,key in m["mapping"].items():
        v=runs[key]
        ok=complete(v) and set(v["nodes"])==set(base["nodes"])
        passed={k for k,z in v.get("states",{}).items() if z=="passed"}
        out["f2p_passed"][a]=len(fail&passed)
        out["regressions"][a]=len(pass0-passed)
        out["resolved"][a]=bool(ok and (pass0|fail)<=passed)
    return out

def paired(rows,a,b):
    pairs=[(r["resolved"][a],r["resolved"][b]) for r in rows]
    w=sum(x and not y for x,y in pairs)
    l=sum(y and not x for x,y in pairs)
    n=w+l
    p=min(1.,2*sum(math.comb(n,k) for k in range(min(w,l)+1))/2**n) if n else 1.
    return dict(n=len(pairs),wins=w,losses=l,ties=len(pairs)-n,delta=(w-l)/len(pairs) if pairs else None,sign_p=p)

def summarize(outputs):
    traj=read("trajectories.json.gz")
    rows={t["id"]:task_grade(t,r,outputs[t["id"]]) for t,r in zip(TASKS,traj)}
    active=[r for r in rows.values() if r["valid"]]
    arms={a:sum(r["resolved"][a] for r in active) for a in ARM}
    project=sorted({r["repo"] for r in rows.values()})
    comparisons={b:{"all":paired(active,"History",b),"leave_one_project_out":{p:paired([r for r in active if r["repo"]!=p],"History",b) for p in project}} for b in ("Latest","Direct")}
    return dict(rows=rows,registered=len(rows),validated=len(active),passed=arms,comparisons=comparisons,
                oracle=sum(any(r["resolved"].values()) for r in active),
                distinct_edits=sum(len({json.dumps(x["edits"]) for x in r["arms"].values()}) for r in traj),
                differing_history=sum(r["history_diff"] for r in rows.values()),
                different_second=sum(len(set(r["second"].values()))>1 for r in rows.values()),image=IMAGE)

def verify():
    checked_seal()
    outputs=read("native.json.gz")
    for t,r in zip(TASKS,read("trajectories.json.gz")):
        _,meta=materials(t,r)
        assert meta=={k:v for k,v in outputs[t["id"]].items() if k!="runs"}
    store("results.json",summarize(outputs),True)
    result=read("results.json")
    print("Replayed",result["validated"],"validated genuine bugs;",result["passed"],"native resolutions.")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    g=cli.add_mutually_exclusive_group(required=True)
    g.add_argument("--measure",action="store_true")
    g.add_argument("--retry-collection",action="store_true",help="retain and rerun only initial zero-collected base and reference environments")
    g.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("requires assertions")
    run(args.retry_collection) if args.measure or args.retry_collection else verify()

