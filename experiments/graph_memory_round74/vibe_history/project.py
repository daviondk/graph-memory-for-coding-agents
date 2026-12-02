"""Static recognizer for evidence in historical bash tool calls. No command execution."""
import ast
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import PurePosixPath
import re
import shlex

from collect import messages

PATH = r"[A-Za-z0-9_@.\-/+]+"
FILES = re.compile(r"(?:[\w@.+-]+/)*[\w@+-][\w@.+-]*\.[\w+-]{1,14}\Z",re.ASCII)
BINARY_DIFF = re.compile(r"^diff --git a/("+PATH+r") b/("+PATH+r")$",re.M)
HEREDOC = re.compile(r"<<\s*['\"]?([A-Za-z_][A-Za-z_0-9]*)['\"]?\s*\n(.*?)\n\1\s*\Z",re.S)
PIPE = re.compile(r"\s+\|\s+(?=(?:head|tail)\b)")

def norm(value, cwd=""):
    if not isinstance(value,str) or not re.fullmatch(PATH,value) or value.startswith("/"):
        return None
    joined=PurePosixPath(cwd)/value
    if ".." in joined.parts or not FILES.fullmatch(joined.as_posix()):
        return None
    return joined.as_posix()

def relative_dir(folder, project):
    """Known checkout roots of a repository, never a basename-only file match."""
    folder=folder.strip().strip("'\"").rstrip("/")
    for root in ("/testbed","/"+project):
        if folder==root:
            return ""
        if folder.startswith(root+"/"):
            part=folder[len(root)+1:]
            if re.fullmatch(PATH,part) and ".." not in PurePosixPath(part).parts:
                return PurePosixPath(part).as_posix()
    return None

def scope(command, project, default):
    matched=re.match(r"^cd\s+([^\s;&]+)\s*&&\s*",command)
    if matched:
        return relative_dir(matched[1],project),command[matched.end():].strip()
    return default,command

def parsed(command):
    try:
        return shlex.split(command,posix=True,comments=False)
    except ValueError:
        return []

def paths_in_output(output,cwd,mode):
    found=set()
    for line in output.splitlines():
        # A complete filename, or a filename at the start of grep output.
        if mode=="numbered":
            prefix=re.match(r"^("+PATH+r"):[1-9][0-9]*:",line)
            if not prefix:
                continue
            token=prefix[1]
        else:
            token=line.rstrip()
        path=norm(token,cwd)
        if path:
            found.add(path)
    return found

def search_mode(cmd):
    if "\n" in cmd or re.search(r"&&|;|\|\||\$\(|`|[<>]",cmd):
        return False
    parts=PIPE.split(cmd)
    if any("|" in p for p in parts) or any(not re.fullmatch(r"(?:head|tail)(?:\s+(?:-n\s+|-)[0-9]+)?\s*",p) for p in parts[1:]):
        return False
    args=parsed(parts[0])
    if not args:
        return False
    if args[0]=="find":
        if any(v.startswith(("-exec","-ok","-delete","-printf","-fprintf","-fprint","-ls","-fls","-print0")) for v in args):
            return None
        return "paths"
    if args[:2]==["git","grep"]:
        args=args[1:]
    if args[0] not in ("rg","grep"):
        return None
    flags={c for opt in args[1:] if re.fullmatch(r"-[a-zA-Z]+",opt) for c in opt[1:]}
    if flags & set("hZzLABCco") or any(a.startswith(("--no-filename","--files-without-match","--heading","--json","--replace","--no-heading=","--null","--context","--only-matching","--count","--color=always")) for a in args):
        return None
    if ("l" in flags or "--files-with-matches" in args or (args[0]=="rg" and "--files" in args)) and all(not p.startswith("cut") for p in parts[1:]):
        return "paths"
    if ("H" in flags or "--with-filename" in args) and ("n" in flags or "--line-number" in args) and all(not p.startswith("cut") for p in parts[1:]):
        return "numbered"
    return None

def python_writes(body,cwd):
    try:
        module=ast.parse(body)
    except (SyntaxError, ValueError, RecursionError):
        return set()
    values={}
    aliases={"Path"}
    found=set()
    def literal(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            return node.value
        if isinstance(node,ast.Name):
            return values.get(node.id)
        if isinstance(node,ast.Call) and node.args:
            fun=node.func
            if (isinstance(fun,ast.Name) and fun.id in aliases) or (isinstance(fun,ast.Attribute) and fun.attr=="Path"):
                return literal(node.args[0]) if len(node.args)==1 else None
        return None
    # Conditional/nested bodies and function definitions are intentionally ignored.
    for stmt in module.body:
        if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name):
            values[stmt.targets[0].id]=literal(stmt.value)
        calls=[]
        if isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Call):
            calls.append(stmt.value)
        if isinstance(stmt,ast.With):
            calls.extend(a.context_expr for a in stmt.items if isinstance(a.context_expr,ast.Call))
        for call in calls:
            fn=call.func
            path=None
            if isinstance(fn,ast.Attribute) and fn.attr in ("write_text","write_bytes") and call.args:
                path=literal(fn.value)
            if isinstance(fn,ast.Name) and fn.id=="open" and call.args:
                mode=literal(call.args[1]) if len(call.args)>1 else next((literal(a.value) for a in call.keywords if a.arg=="mode"),"r")
                if mode and any(ch in mode for ch in "wax"):
                    path=literal(call.args[0])
            if p:=norm(path,cwd):
                found.add(p)
    return found

def write_paths(cmd,cwd):
    head=cmd.split("\n",1)[0]
    doc=HEREDOC.search(cmd)
    args=parsed(head)
    if not args:
        return set()
    if args[0] in ("python","python3") and doc and re.fullmatch(r"python3?\s+-?\s*<<\s*['\"]?\w+['\"]?\s*",head):
        return python_writes(doc[2],cwd)
    if args[0]=="apply_patch" and doc and re.fullmatch(r"apply_patch\s*<<\s*['\"]?\w+['\"]?\s*",head):
        return {p for x in re.findall(r"^\*\*\* (?:Update|Add|Delete) File: (.+?)\s*$",doc[2],re.M) if (p:=norm(x,cwd))}
    if args[0]=="cat" and doc:
        path=re.search(r"(?:^|\s)>{1,2}\s*['\"]?("+PATH+r")['\"]?(?:\s|$)",head)
        exact_cat=re.fullmatch(r"cat\s+(?:(?:>{1,2}\s*['\"]?"+PATH+r"['\"]?\s+<<\s*['\"]?\w+['\"]?)|(?:<<\s*['\"]?\w+['\"]?\s+>{1,2}\s*['\"]?"+PATH+r"['\"]?))\s*",head)
        if path and exact_cat:
            p=norm(path[1],cwd)
            return {p} if p else set()
    if "\n" not in cmd and args[0]=="sed" and any(a=="-i" or a.startswith("-i.") for a in args[1:]) and not re.search(r"[&|;<>`]|\$\(",cmd):
        p=norm(args[-1],cwd)
        return {p} if p else set()
    return set()

def is_test(cmd):
    if "\n" in cmd or re.search(r"[;|&`<>]|\$\(",cmd):
        return False
    args=parsed(cmd)
    while args and re.fullmatch(r"\w+=[^\s]*",args[0]):
        args=args[1:]
    if not args:
        return False
    if any(t in args for t in ("--version","-V","--help","-h","--collect-only","--co","--setup-plan","--setup-only","--listTests","--list","--no-run","--if-present","--passWithNoTests","--dry-run","-DskipTests")):
        return False
    starts=[("pytest",),("py.test",),("python","-m","pytest"),("python3","-m","pytest"),("python","-m","unittest"),
            ("python3","-m","unittest"),("go","test"),("cargo","test"),("npm","test"),("npm","run","test"),
            ("pnpm","test"),("yarn","test"),("npx","jest"),("npx","vitest","run"),("node","--test"),
            ("mvn","test"),("./mvnw","test"),("./gradlew","test"),("gradle","test"),("bundle","exec","rspec")]
    return any(tuple(args[:len(s)])==s for s in starts)

def has_test_result(output):
    text=re.sub(r"\x1b\[[0-9;]*m","",output)
    if re.search(r"^\s*Ran [1-9][0-9]* tests? in [0-9.]+s\s*$",text,re.M) and re.search(r"^OK(?:\s*\(.*\))?\s*$",text,re.M):
        return True
    if re.search(r"^ok\s+[^\s]+\s+[0-9]+(?:\.[0-9]+)?s(?:\s+.*)?$",text,re.M) and "[no tests to run]" not in text:
        return True
    return bool(re.search(r"(?m)^(?:\s*={2,}\s*)?[1-9][0-9]* passed(?:,| in |\s*=|\s*$)|^\s*[1-9][0-9]* passing(?:\s|$)|^test result: ok\. [1-9][0-9]* passed;|^\s*Tests[:\s]+.*?\b[1-9][0-9]* passed\b|^# pass [1-9][0-9]*\s*$",text))

def pseudonym(repo,path):
    return hashlib.sha256((repo+"\x00"+path).encode()).hexdigest()[:20]

def project(key,rec):
    raw,digest=rec
    msgs=messages(raw)
    repo=key.rsplit("-",1)[0]
    project_name=repo.split("__")[-1]
    stats=Counter()
    roles=Counter(m.get("role") for m in msgs if isinstance(m,dict))
    submitted=set()
    for m in msgs:
        if m.get("role")=="exit":
            ext=m.get("extra") or {}
            patch=ext.get("submission")
            if ext.get("exit_status")=="Submitted" and isinstance(patch,str):
                for a,b in BINARY_DIFF.findall(patch):
                    if p:=norm(b):
                        submitted.add(p)
    calls=Counter()
    replies=defaultdict(list)
    for i,m in enumerate(msgs):
        if m.get("role")=="assistant":
            calls.update(t.get("id") for t in (m.get("tool_calls") or []))
        elif m.get("role")=="tool":
            replies[m.get("tool_call_id")].append(i)
    steps=[]
    for i,m in enumerate(msgs):
        ts=m.get("tool_calls") or []
        if m.get("role")!="assistant" or not ts:
            continue
        stats["calls"]+=len(ts)
        if len(ts)!=1:
            stats["parallel_calls"]+=len(ts)
            continue
        t=ts[0]; tid=t.get("id"); f=t.get("function") or {}
        res=replies.get(tid,[])
        if not tid or calls[tid]!=1 or len(res)!=1 or res[0]!=i+1 or f.get("name")!="bash":
            stats["unmatched_or_nonadjacent"]+=1
            continue
        try:
            a=json.loads(f["arguments"]) if isinstance(f["arguments"],str) else f["arguments"]
            cmd=a["command"].strip()
        except (ValueError,TypeError,KeyError,AttributeError):
            stats["unparseable"]+=1
            continue
        ext=msgs[res[0]].get("extra") or {}
        stats["paired_singleton"]+=1
        if type(ext.get("returncode")) is not int or ext["returncode"]!=0 or ext.get("exception") or ext.get("exception_info"):
            stats["exceptions_or_nonzero"]+=1
            continue
        stats["successful_singleton"]+=1
        steps.append((i,cmd,ext.get("raw_output") or ""))
    default=None
    seen={}
    writes={}
    tests=[]
    events=[]
    for i,full,output in steps:
        if full=="pwd" and len(output.strip().splitlines())==1:
            default=relative_dir(output.strip(),project_name)
        cwd,cmd=scope(full,project_name,default)
        if cwd is None:
            continue
        if is_test(cmd):
            stats["zero_exit_test_command"]+=1
        if is_test(cmd) and has_test_result(output):
            tests.append(i)
            events.append([i,"t",[]])
            stats["successful_test"]+=1
        mode=search_mode(cmd)
        if mode:
            found=paths_in_output(output,cwd,mode)
            stats["successful_search"]+=1
            if found:
                stats["search_with_paths"]+=1
            for path in found & submitted:
                seen.setdefault(path,i)
            retained=sorted(pseudonym(repo,p) for p in found & submitted)
            if retained:
                events.append([i,"s",retained])
        edited=write_paths(cmd,cwd)&submitted
        if edited:
            stats["witnessed_change"]+=1
            events.append([i,"w",sorted(pseudonym(repo,p) for p in edited)])
            for path in edited:
                if path in seen and seen[path]<i:
                    writes.setdefault(path,i)
    chain={p for p,time in writes.items() if any(t>time for t in tests)}
    return {"sha":digest,"roles":dict(roles),"counts":dict(stats),
            "submitted":sorted(pseudonym(repo,p) for p in submitted),
            "chain":sorted(pseudonym(repo,p) for p in chain),"events":events}
