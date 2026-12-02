"""Reconstruct the only measured chain with an independent, case-specific witness."""
import ast
from hashlib import sha256
import json
from pathlib import PurePosixPath
import shlex
import sys
from inventory import BASE, HERE
from replay import independent_submission, read
from small_screen import timestamp


def inspect():
    rows=read("all-projections.json.gz")
    positives=[k for k,v in rows.items() if v.get("chain")]
    assert positives==["google__yamlfmt-36"]
    key=positives[0]; repo=key.rsplit("-",1)[0]
    archive_path=next(x[0] for x in read("manifest.json.gz")["items"] if x[0].split("/")[-2]==key)
    data=(BASE/archive_path).read_bytes()
    assert sha256(data).hexdigest()==rows[key]["sha"]
    obj=json.loads(data)
    messages=obj["messages"] if isinstance(obj,dict) else obj
    def command(i):
        prefix,rest=json.loads(messages[i]["tool_calls"][0]["function"]["arguments"])["command"].split(" && ",1)
        cd,folder=shlex.split(prefix)
        assert cd=="cd"
        root=next(r for r in ("/testbed","/"+repo.split("__")[-1]) if folder==r or folder.startswith(r+"/"))
        return PurePosixPath(folder).relative_to(root),rest
    cwd,search=command(14)
    assert shlex.split(search)[0]=="find"
    output=messages[15]["extra"]["raw_output"]
    names={str(cwd/PurePosixPath(s.strip())) for s in output.splitlines() if s.strip()}
    folder,change=command(150)
    body=ast.parse("\n".join(change.splitlines()[1:-1]))
    with_io=next(x for x in body.body if isinstance(x,ast.With))
    cm=with_io.items[0]; op=cm.context_expr
    assert isinstance(op,ast.Call) and isinstance(op.func,ast.Name) and op.func.id=="open"
    path_node,mode=op.args
    assert isinstance(path_node,ast.Constant) and isinstance(mode,ast.Constant) and mode.value in {"w","a","x"}
    p=str(folder/PurePosixPath(path_node.value))
    match=sha256((repo+"\0"+p).encode()).hexdigest()[:20]
    assert p in names and match in independent_submission(messages,repo) and rows[key]["chain"]==[match]
    value=with_io.body[0].value
    assert isinstance(value,ast.Call) and value.func.attr=="write" and value.func.value.id==cm.optional_vars.id
    assert len(value.args)==1
    arg=value.args[0]
    if isinstance(arg,ast.Name):
        arg=next(x.value for x in body.body if isinstance(x,ast.Assign) and x.targets[0].id==arg.id)
    assert isinstance(arg,ast.Constant) and isinstance(arg.value,str) and arg.value
    tests=[]
    for i in [162,164]:
        _,check=command(i)
        words=shlex.split(check)
        assert words[:2]==["go","test"]
        tests.append(dict(index=i,all_packages_argument="./..." in words,
                          changed_file_literal_present=p in words))
    times=[timestamp(messages[i]) for i in [14,15,150,151,162,163,164,165]]
    assert all(t is not None for t in times) and times==sorted(times)
    return dict(source=key,file_token=match,search_index=14,change_index=150,observed_find_output_path=True,
                literal_nonempty_write_in_with_block=True,submitted_header_agrees=True,
                times_increase_across_all_four_calls_and_responses=True,tests=tests)


if __name__=="__main__":
    result=inspect(); p=HERE/"chain-witness.json"
    blob=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if "--verify" in sys.argv:assert p.read_bytes()==blob
    else:p.write_bytes(blob)
    print(result)
