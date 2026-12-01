"""Static evidence extracted from one bounded source prefix; compare only with existing shortlist names."""
import ast
import posixpath
import sys
from pathlib import PurePosixPath
from collect import EXP
sys.path.insert(0,str(EXP/"graph_memory_round54/code_links"))
from edges import parse,cleanmodule
sys.path.insert(0,str(EXP/"graph_memory_round65/navigation"))
from ranking import declarations

JS={".ts",".tsx",".js",".jsx",".mjs",".cjs"}
def view(blob):
    if len(blob)==4096 and not blob.endswith(b"\n"):
        i=blob.rfind(b"\n")
        blob=blob[:i+1] if i>=0 else b""
    return blob.decode("utf8").lstrip("\ufeff")


def python_specs(path,text):
    parent=list(PurePosixPath(path).parts[:-1])
    numbered="\n".join(f"{i}\t{line}" for i,line in enumerate(text.splitlines(),1))
    refs=[]
    for st in declarations(numbered):
        if isinstance(st,ast.Import):
            modules=[a.name for a in st.names]
            levels=0
        else:
            levels=st.level; p=st.module or ""
            modules=([p] if p else [])+[".".join(filter(None,[p,a.name])) for a in st.names if a.name!="*"]
        if levels and levels-1>len(parent):
            continue
        for mod in modules:
            tail="/".join(mod.split("."))
            if not tail:
                continue
            if levels:
                stem="/".join(parent[:len(parent)-(levels-1)]+[tail])
                spec=("relative",stem)
            else:
                spec=("absolute",tail)
            if spec not in refs:
                refs.append(spec)
    return refs


def project(path,repo,text):
    ext=PurePosixPath(path).suffix.lower()
    if ext==".py":
        return dict(ext=ext,refs=python_specs(path,text))
    scope=parse(path,text,repo)
    return dict(ext=ext,refs=sorted(t for t in scope.imports if t))


def crate(path):
    parts=PurePosixPath(path).parts
    if "src" not in parts[:-1]:
        return None
    last=max(i for i,s in enumerate(parts[:-1]) if s=="src")
    return "/".join(parts[:last+1])


def py_matches(refs,paths):
    ans=set()
    for kind,stem in refs:
        suffix=[stem+".py",stem+"/__init__.py"]
        if kind=="relative":
            ans.update(set(suffix)&set(paths))
        else:
            exact={p for p in paths if any(p==prefix+end for end in suffix for prefix in ("","src/","lib/"))}
            ans.update(exact)
            supplemental={p for p in paths if any(p.endswith("/"+end) for end in suffix)}-exact
            if not exact and len(supplemental)==1:
                ans.update(supplemental)
    return ans


def targets(spec,anchor,repo,paths):
    ext=spec["ext"];refs=spec["refs"];found=set()
    if ext==".py":
        return py_matches(refs,paths) - {anchor}
    if ext in JS:
        for p in paths:
            e=PurePosixPath(p).suffix
            if e in JS and p[:-len(e)].removesuffix("/index") in refs:
                found.add(p)
    elif ext==".rs" and crate(anchor):
        options={p:cleanmodule(p) for p in paths if p.endswith(".rs") and crate(p)==crate(anchor)}
        for ref in refs:
            match=[p for p,mod in options.items() if mod and (mod==ref or ref.startswith(mod+"."))]
            if match:
                depth=max(options[p].count(".") for p in match)
                best=[p for p in match if options[p].count(".")==depth]
                if len(best)==1:
                    found.add(best[0])
    elif ext==".java":
        for p in paths:
            pref="/"+p
            if p.endswith(".java") and "/java/" in pref:
                mod=pref.rsplit("/java/",1)[1][:-5].replace("/",".")
                if any(mod==ref or ref.startswith(mod+".") for ref in refs):
                    found.add(p)
    elif ext==".go":
        base="github.com/"+repo
        for ref in refs:
            if ref!=base and not ref.startswith(base+"/"):
                continue
            folder=ref[len(base):].strip("/")
            vals=[p for p in paths if p.endswith(".go") and not p.endswith("_test.go") and posixpath.dirname(p)==folder]
            if len(vals)==1:
                found.add(vals[0])
    return found-{anchor}
