"""Collect real parent-path diffs without downloading Git blobs or issue patches."""
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round61/observed_git"
URL="https://github.com/sphinx-doc/sphinx.git"
HASH="4df648e6a96a06a8f17b3f98337e02f11abbf9cd2e83b4ac47a77463322c1198"


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def store(p,data):
    if p.suffix==".gz":
        body=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
        p.write_bytes(gzip.compress(body,mtime=0))
    else:
        p.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n",encoding="utf-8")


def git(path,*args,body=None):
    env={**os.environ,"GIT_TERMINAL_PROMPT":"0","GCM_INTERACTIVE":"never","GIT_NO_LAZY_FETCH":"1"}
    result=subprocess.run(["git","-c","credential.helper=","-C",str(path),*args],input=body,
                          capture_output=True,env=env,timeout=155,check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf8","replace"))
    return result.stdout


def copy_types(path):
    response=git(path,"cat-file","--batch-all-objects","--batch-check=%(objecttype)")
    counts=Counter(response.decode().splitlines())
    assert set(counts)=={"commit","tree"},counts
    return dict(counts)


def get_path(path,a,b):
    # Raw true parent order. Traversing only parents proven descendant of a
    # never crosses to a divergent branch and then invents a transition.
    allowed=set(git(path,"rev-list","--ancestry-path",a+".."+b).decode().splitlines())|{a}
    parent_rows=git(path,"rev-list","--parents",b).decode().splitlines()
    parents={fields[0]:fields[1:] for line in parent_rows if (fields:=line.split())}
    tip=b
    result=[]
    while tip!=a:
        matches=[(idx,p) for idx,p in enumerate(parents[tip]) if p in allowed]
        assert matches,(a,b,tip)
        index,prev=matches[0]
        result.append((prev,tip,index,len(parents[tip])))
        tip=prev
    return list(reversed(result))


def diff(path,steps):
    # diff-tree --stdin accepts a commit followed by a custom comparison parent's SHA.
    custom="".join(child+" "+parent+"\n" for parent,child,*_ in steps).encode()
    records=git(path,"diff-tree","--stdin","--root","--always","--no-renames","--no-ext-diff",
                "--no-textconv","-r","--name-only","-z","--format=%x00@@%H%x00","--","*.py",body=custom)
    result=[]
    for block in re.split(rb"\x00@@(?=[0-9a-f]{40}\x00)",records)[1:]:
        sha,suffix=block.split(b"\0",1)
        suffix=suffix.removeprefix(b"\0").removeprefix(b"\n")
        names=sorted(p.decode("utf8","surrogateescape") for p in suffix.split(b"\0") if p)
        assert all(p.endswith(".py") for p in names) and len(set(names))==len(names)
        result.append([sha.decode(),names])
    assert [r[0] for r in result]==[s[1] for s in steps],(len(result),len(steps))
    return result


def raw_parents(path,steps):
    batch="".join(s[1]+"\n" for s in steps).encode()
    payload=git(path,"cat-file","--batch",body=batch)
    pos=0
    verified={}
    for previous,sha,index,n in steps:
        end=payload.index(b"\n",pos)
        reported,kind,size=payload[pos:end].split()
        size=int(size)
        content=payload[end+1:end+1+size]
        assert reported.decode()==sha and kind==b"commit"
        assert hashlib.sha1(b"commit "+str(size).encode()+b"\0"+content).hexdigest()==sha
        parents=[line[7:].decode() for line in content.split(b"\n\n",1)[0].splitlines() if line.startswith(b"parent ")]
        assert len(parents)==n and parents[index]==previous
        verified[sha]=parents
        pos=end+size+2
    assert pos==len(payload)
    return verified


def gather():
    pins=read(OLD/"sources.json")["bases"]
    with TemporaryDirectory(dir=HERE,prefix="objects-") as tmp:
        path=Path(tmp)
        git(path,"init","--bare","--quiet")
        git(path,"remote","add","origin",URL)
        git(path,"config","remote.origin.promisor","true")
        git(path,"config","remote.origin.partialclonefilter","blob:none")
        git(path,"fetch","--quiet","--no-tags","--filter=blob:none","--depth=2304","origin",*pins.values())
        types=copy_types(path)
        # Sort by number of other pinned bases that really occur in the full parent DAG.
        reach={a:set(git(path,"rev-list",rev).decode().splitlines()) for a,rev in pins.items()}
        order=sorted(pins,key=lambda issue:sum(s in reach[issue] for s in pins.values()))
        assert all(pins[a] in reach[b] for a,b in zip(order,order[1:]))
        steps_out=[]
        for a,b in zip(order,order[1:]):
            steps=get_path(path,pins[a],pins[b])
            changes=diff(path,steps)
            earlier=read(OLD/(b+".json.gz"))
            origin={sha:paths for sha,paths in earlier["rows"]}
            overlap=0
            for (prev,cur,index,_),(_,names) in zip(steps,changes,strict=True):
                if index==0 and cur in origin:
                    assert names==origin[cur]
                    overlap+=1
                else:
                    # An ordinary explicit two-tree diff checks the non-first-parent merge.
                    raw=git(path,"diff","--no-renames","--no-textconv","--no-ext-diff","--name-only","-z",prev,cur,"--","*.py")
                    assert sorted(x.decode("utf8","surrogateescape") for x in raw.split(b"\0") if x)==names
            steps_out.append(dict(source=a,target=b,raw_git_parents=raw_parents(path,steps),rows=[[p,c,i,n,paths] for (p,c,i,n),(_,paths) in
                        zip(steps,changes,strict=True)],old_first_parent_matches=overlap))
        assert copy_types(path)==types
        space=sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
        assert space<100*1024**2
    return dict(protocol=HASH,url=URL,bases=pins,order=order,arcs=steps_out,objects=types,temp_bytes=space)


def check(chains):
    assert chains["bases"]==read(OLD/"sources.json")["bases"] and chains["protocol"]==HASH
    assert set(chains["objects"])=={"tree","commit"}
    seen=set()
    for arc in chains["arcs"]:
        last=chains["bases"][arc["source"]]
        for p,c,index,n,names in arc["rows"]:
            assert p==last and c not in seen and 0<=index<n and names==sorted(set(names))
            assert all(x.endswith(".py") for x in names)
            assert len(arc["raw_git_parents"][c])==n and arc["raw_git_parents"][c][index]==p
            last=c
            seen.add(c)
        assert last==chains["bases"][arc["target"]]
    return [[a["source"],a["target"],len(a["rows"]),sum(x[2]>0 for x in a["rows"]),a["old_first_parent_matches"]] for a in chains["arcs"]]


if __name__=="__main__":
    assert hashlib.sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==HASH
    archive=HERE/"ancestry.json.gz"
    if "--verify" not in sys.argv:
        chains=gather()
        check(chains)
        store(archive,chains)
    print(check(read(archive)))
