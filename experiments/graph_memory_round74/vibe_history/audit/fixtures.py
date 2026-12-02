"""Replay harmless artificial tool messages into both parsers as inert strings."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import project as current
import project_v1 as original


def pair(tag, command, output="", rc=0):
    a={"role":"assistant","tool_calls":[{"id":tag,"function":{"name":"bash","arguments":json.dumps({"command":command})}}]}
    b={"role":"tool","tool_call_id":tag,"extra":{"raw_output":output,"returncode":rc}}
    return [a,b]


def examples():
    root="cd /testbed && "
    p="src/item.py"
    s=pair("s",root+"grep -l item src",p)
    w=pair("w",root+"sed -i 's/left/right/' "+p)
    t=pair("t",root+"pytest -q","1 passed in 0.02s")
    e=[{"role":"exit","extra":{"exit_status":"Submitted","submission":"diff --git a/"+p+" b/"+p+"\n"}}]
    no_result=pair("t",root+"pytest -q","")
    cases={}
    def add(name,msgs,expected,meaning="contract"):
        cases[name]=(msgs,expected,meaning)
    add("ordinary_chain",s+w+t+e,True)
    add("explicit_worktree_subdirectory",pair("s","cd /testbed/src && grep -l item .","item.py")+w+t+e,True)
    add("unknown_root",pair("s","grep -l item src",p)+w+t+e,False)
    add("observed_pwd",pair("d","pwd","/testbed")+pair("s","grep -l item src",p)+w+t+e,True)
    add("check_before_change",s+t+w+e,False)
    add("write_before_search",w+s+t+e,False)
    add("no_submission",s+w+t,False)
    add("case_sensitive",pair("s",root+"grep -l item src","src/ITEM.py")+w+t+e,False)
    add("different_directory",pair("s",root+"grep -l item .","alt/item.py")+w+t+e,False)
    add("unlabelled_grep_content",pair("s",root+"grep item README.md",p+":2:item")+w+t+e,False)
    add("write_pipeline",s+pair("w",root+"sed -i 's/a/b/' src/left.py | cat "+p)+t+e,False)
    add("go_no_test_files",s+w+pair("t",root+"go test ./...","?   demo/pkg  [no test files]")+e,False)
    add("go_cached_only",s+w+pair("t",root+"go test ./...","ok  demo/pkg  (cached)")+e,False)
    add("go_timed_package_only",s+w+pair("t",root+"go test ./...","ok  demo/pkg  0.020s")+e,True,"successful_package_verdict")
    add("pytest_setup_only",s+w+pair("t",root+"pytest --setup-only","1 passed in 0.02s")+e,False)
    add("absent_test_result",s+w+no_result+e,False)
    add("boolean_returncode",s+w+pair("t",root+"pytest -q","1 passed in 0.02s",False)+e,False)
    bad=deepcopy(t);bad[1]["extra"]["exception_info"]="synthetic"
    add("tool_exception",s+w+bad+e,False)
    add("duplicate_call_id",s+w+t+t+e,False)
    add("intervening_message",s+w+[t[0],{"role":"user"},t[1]]+e,False)
    multi=deepcopy(s);multi[0]["tool_calls"]+=deepcopy(pair("parallel",root+"pwd")[0]["tool_calls"])
    add("parallel_search",multi+w+t+e,False)
    add("wrapper_zero_even_with_failures",s+w+pair("t",root+"npm test","1 passed, 1 failed in 0.1s")+e,True,"synthetic_false_positive")
    add("unittest_all_skipped",s+w+pair("t",root+"python -m unittest","Ran 1 test in 0.001s\n\nOK (skipped=1)")+e,True,"synthetic_false_positive")
    add("write_may_have_been_noop",s+pair("w",root+"sed -i 's/never-occurs/x/' "+p)+t+e,True,"write_intent_only")
    return cases


def measure():
    rows={}
    for label,(messages,expect,meaning) in examples().items():
        get=lambda mod: bool(mod.project("lab__demo-12",(messages,"fixture"))["chain"])
        first,second=get(original),get(current)
        assert second==expect,label
        rows[label]={"v1":first,"v2":second,"interpretation":meaning}
    return {"v2_sha256":sha256(Path(current.__file__).read_bytes()).hexdigest(),"cases":rows}


if __name__=="__main__":
    result=measure()
    b=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    p=HERE/"fixtures.json"
    if "--verify" in sys.argv:assert p.read_bytes()==b
    else:p.write_bytes(b)
    print(len(result["cases"]),"cases.",[k for k,v in result["cases"].items() if v["v1"]!=v["v2"]])
