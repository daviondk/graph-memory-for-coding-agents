"""Use an explicit editor operation followed by a raw Python fragment, without JSON line strings."""
import ast
import difflib
import json
from pathlib import Path
import re
import sys
import tempfile
import textwrap

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import generate as primary
from common import IMAGES, TASKS, h, inventory
from public import execute
from probes import PROBES

EDITOR = ("You are maintaining a Python repository. Implement the issue with ONE editor operation on the original code. "
          "First line: ADD X to append a NEW class method after slot X; BODY X to replace only the executable body of existing "
          "function X (do not repeat its signature); LINE X N to replace source line N in X with a statement or block. "
          "Then output ordinary Python code without line numbers, quotes around lines, or Markdown fences. "
          "For ADD the first code line must be def method(self,...):. For BODY and LINE start with the actual statement. "
          "Left-align the first line and preserve relative indentation of following lines. End with a separate END line. "
          "Prefer a focused, runnable fix. Use SKIP only when no proposal can be made. No new imports, I/O, tests, or explanations.")

def save(name,obj):
    primary.save("anchor/"+name,obj)

def load(name):
    return primary.load("anchor/"+name)

def headers(shown):
    allowed = []
    for label, slot in shown.items():
        if "." in slot["key"].split("::")[1]:
            allowed.append("ADD "+label)
        allowed.append("BODY "+label)
        allowed.extend(f"LINE {label} {n}" for n in slot["nums"])
    return allowed

def grammar(options):
    return ('root ::= "SKIP" | action "\\n" code "\\nEND"\n' +
            'action ::= '+ ' | '.join(json.dumps(op) for op in options) +
            '\ncode ::= [^\u0060\\x00-\\x09\\x0b-\\x1f]+')

def decode(sources, defs, shown, answer):
    if answer == "SKIP":
        return "", "skip"
    parts = answer.splitlines()
    if len(parts)<3 or parts[-1]!="END" or parts[0] not in headers(shown):
        return "", "format"
    fields = parts[0].split()
    mode, slot = fields[:2]
    key = shown[slot]["key"]
    info = defs[key]
    path = info["path"]
    lines = sources[path]
    chunk = textwrap.dedent("\n".join(parts[1:-1])).strip("\n")
    if not chunk.strip() or len(chunk.splitlines())>180 or any(len(l)>500 for l in chunk.splitlines()):
        return "", "format"
    forbidden = re.compile(r'\b(?:exec|eval|compile|__import__|open|breakpoint|subprocess|ctypes|globals|locals|builtins|socket|shutil)\s*[.(]|^\s*(?:from\s|import\s)',re.MULTILINE)
    if forbidden.search(chunk):
        return "", "disallowed"
    nodes = [node for node in ast.walk(ast.parse("\n".join(lines))) if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))
             and node.name==info["name"].split(".")[-1] and node.end_lineno==info["end"]]
    if len(nodes)!=1:
        return "", "ambiguous"
    node = nodes[0]
    old = [s+"\n" for s in lines]
    new = list(old)
    try:
        if mode=="ADD":
            proposal=ast.parse(chunk)
            if len(proposal.body)!=1 or not isinstance(proposal.body[0],(ast.FunctionDef,ast.AsyncFunctionDef)):
                return "", "invalid-method"
            prefix=" "*node.col_offset
            start=stop=node.end_lineno
            change="\n"+textwrap.indent(chunk,prefix)
        elif mode=="BODY":
            body=[s for s in node.body if s.lineno not in info["doc"]]
            if not body:
                return "", "empty-body"
            start,stop=body[0].lineno-1,node.end_lineno
            change=textwrap.indent(chunk," "*body[0].col_offset)
        else:
            line=int(fields[2])
            start,stop=line-1,line
            source=lines[start]
            change=textwrap.indent(chunk,source[:len(source)-len(source.lstrip())])
        new[start:stop]=[s+"\n" for s in change.split("\n")]
        ast.parse("".join(new))
    except (SyntaxError,ValueError):
        return "", "invalid-python"
    patch="".join(difflib.unified_diff(old,new,"a/"+path,"b/"+path))
    return patch, "admitted" if patch else "unchanged"

def observe(iid, hashes, diff, baseline):
    try:
        return execute(iid,hashes,diff)
    except RuntimeError as err:
        raw=str(err)
        if not re.search(r'File "<string>", line \d+, in measure',raw):
            raise
        return dict(image="sha256:"+IMAGES[iid],patch_sha=h(diff),probe_sha=h(PROBES[iid]),
                    checks=[[label,False] for label,_ in baseline["checks"]],covered={},stdout="",stderr=raw,
                    raw=raw,unhandled_probe_exception=True)

def run():
    assert not (HERE/"prediction-seal.json").exists()
    parent_seal = primary.load("prediction-seal.json")
    assert all(h((HERE.parent/k).read_bytes())==v for k,v in parent_seal.items())
    parents=primary.load("trajectories.json.gz")
    resume=(HERE/"trajectories.json.gz").is_file()
    traces=load("trajectories.json.gz") if resume else {}
    calls=load("calls.json.gz") if resume else {}
    with tempfile.TemporaryDirectory() as temp:
        primary.rt.local.HERE = Path(temp)
        with primary.rt.local.local() as hw:
            save("hardware-resume.json" if resume else "hardware.json",hw)
            for iid in sorted(TASKS):
                if iid in traces:
                    continue
                row=parents[iid]
                sources,hashes,defs=inventory(iid)
                assert hashes==row["modules"]
                obs={"base":row["observations"]["base"]}
                candidate={"base":""}
                attempts={}
                for name in primary.NAMES[1:]:
                    history="Observed clean source public check: "+primary.checks(obs["base"])
                    if name=="second":
                        history+="\nPrevious attempt relative to original:\n"+primary.clipped(primary.summarize(candidate["first"]),1200)
                        history+="\nPrevious attempt public check: "+primary.checks(obs["first"])
                        history+="\nSupply a complete alternative implementation relative to the original code, addressing any remaining issue."
                    selected=row["attempts"][name]["selected"]
                    for text,shown in primary.edit_options(row["issue"],selected,defs,sources,history):
                        if sum(map(len,primary.rt.render(EDITOR,text)))<=2400:
                            break
                    key,answer,_=primary.call(EDITOR,[(text,shown)],2400,640,grammar(headers(shown)),calls)
                    diff,status=decode(sources,defs,shown,answer)
                    candidate[name]=diff
                    attempts[name]=dict(edit=key,shown=shown,selected=selected,status=status,patch=diff)
                    seen=next((v for v in obs.values() if v["patch_sha"]==h(diff)),None)
                    obs[name]=seen or observe(iid,hashes,diff,obs["base"])
                    print(iid,name,status,len(diff),primary.checks(obs[name]),flush=True)
                pred=primary.readout(iid,row["issue"],candidate,obs,calls)
                traces[iid] = {k:row[k] for k in ("base","modules","issue","issue_sha")} | dict(
                    attempts=attempts, observations=obs, predictions=pred)
                save("calls.json.gz",calls)
                save("trajectories.json.gz",traces)
                print(iid,"choices complete",flush=True)
    names=["PROTOCOL_RU.md","INTERRUPTION_RU.md","anchors.py","grade_anchor.py","verify_anchor.py","hardware.json","trajectories.json.gz","calls.json.gz","../prediction-seal.json"]
    if resume:
        names.extend(["hardware-resume.json","resume-checkpoint.json"])
    save("prediction-seal.json",{n:h((HERE/n).read_bytes()) for n in names})

if __name__=="__main__":
    run()
