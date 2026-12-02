"""Fetch only commit and tree objects reachable from the benchmark's exact pre-task SHA."""
from collections import Counter
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
import requests

DISK=Lock()
LIMIT=4_000_000

def packet(s):
    data=s.encode()
    return f"{4+len(data):04x}".encode()+data

def pack(slug,base):
    url=f"https://github.com/{slug}.git/git-upload-pack"
    want=packet("want "+base+" multi_ack_detailed side-band-64k ofs-delta filter\n")
    body=want+packet("deepen 65\n")+packet("filter blob:none\n")+b"0000"+packet("done\n")
    headers={"Content-Type":"application/x-git-upload-pack-request","Accept":"application/x-git-upload-pack-result"}
    payload=bytearray()
    with requests.post(url,data=body,headers=headers,stream=True,timeout=(12,50)) as r:
        r.raise_for_status()
        while True:
            size=r.raw.read(4)
            if not size:
                break
            n=int(size,16)
            if n==0:
                continue
            block=r.raw.read(n-4)
            if len(block)!=n-4:
                raise ValueError("truncated git packet")
            if block.startswith(b"ERR"):
                raise ValueError("server rejected requested object")
            if block[:1]==b"\x03":
                raise ValueError("remote fatal response")
            if block[:1]==b"\x01":
                payload.extend(block[1:])
                if len(payload)>LIMIT:
                    raise ValueError("metadata pack exceeded 4MB")
    if len(payload)<32 or payload[:4]!=b"PACK" or hashlib.sha1(payload[:-20]).digest()!=payload[-20:]:
        raise ValueError("pack checksum mismatch")
    return bytes(payload)

def git(cwd,*args,data=None):
    cmd=["git","-C",str(cwd),*args]
    p=subprocess.run(cmd,input=data,capture_output=True,timeout=60)
    if p.returncode:
        raise ValueError(f"{args[0]} failed: "+p.stderr.decode("utf-8","replace")[:200])
    return p.stdout

def unpack(directory,payload):
    git(directory,"init","--bare","--template=")
    git(directory,"index-pack","--stdin",data=payload)
    raw=git(directory,"cat-file","--batch","--batch-all-objects")
    objects={};idx=0;types=Counter()
    while idx<len(raw):
        end=raw.index(b"\n",idx)
        oid,kind,size=raw[idx:end].split()
        n=int(size);data=raw[end+1:end+1+n]
        idx=end+2+n
        assert raw[idx-1:idx]==b"\n" and kind in (b"tree",b"commit",b"tag")
        assert hashlib.sha1(kind+b" "+size+b"\0"+data).hexdigest()==oid.decode()
        objects[oid.decode()]=(kind,data);types[kind.decode()]+=1
    return objects,dict(types)

def project(objects,base):
    cache={}
    def leaves(oid):
        if oid in cache:
            return cache[oid]
        kind,raw=objects[oid]
        assert kind==b"tree"
        result=[];pos=0
        while pos<len(raw):
            stop=raw.index(b"\0",pos)
            mode,name=raw[pos:stop].split(b" ",1)
            child=raw[stop+1:stop+21].hex();pos=stop+21
            label=name.decode("utf-8","surrogateescape")
            if mode==b"40000":
                result.extend((label+"/"+s,ref) for s,ref in leaves(child))
            elif mode!=b"160000":
                result.append((label,(mode,child)))
        cache[oid]=result
        return result
    def parent_tree(oid):
        kind,data=objects[oid]
        assert kind==b"commit"
        headers=data.split(b"\n\n",1)[0].splitlines()
        tree=headers[0][5:].decode()
        parent=next((x[7:].decode() for x in headers if x.startswith(b"parent ")),None)
        return parent,dict(leaves(tree))
    current=base
    parent,previous=parent_tree(base)
    catalog=sorted(previous)
    transitions=[]
    while parent in objects and len(transitions)<64:
        grandparent,older=parent_tree(parent)
        changed=sorted(k for k in previous.keys()|older.keys() if previous.get(k)!=older.get(k))
        transitions.append([current,parent,changed])
        current,parent,previous=parent,grandparent,older
    return catalog,transitions

def names_z(raw):
    return [s.decode("utf-8","surrogateescape") for s in raw.split(b"\0") if s]

def acquire(slug,base):
    error=None
    for attempt in range(2):
        try:
            payload=pack(slug,base)
            break
        except (ValueError,OSError) as exc:
            error=str(exc)
            if "exceeded" in error:
                break
    else:
        payload=None
    if error and "exceeded" in error:
        payload=None
    if not payload:
        return fallback(slug,base,error)
    # At most one <=4 MB temporary Git object store is live, even when downloads overlap in RAM.
    with DISK,TemporaryDirectory(prefix="r69-objects-",dir="D:/CodexResearch") as tmp:
        d=Path(tmp);objects,types=unpack(d,payload)
        catalog,transitions=project(objects,base)
        ls=git(d,"ls-tree","-r","--full-tree","-z",base)
        cli=sorted(x.split(b"\t",1)[1].decode("utf-8","surrogateescape") for x in ls.split(b"\0")
                   if x and x.split(b"\t",1)[0].split()[1]==b"blob")
        assert cli==catalog
        for index in sorted({i for i in (0,len(transitions)//2,len(transitions)-1) if i>=0 and i<len(transitions)}):
            cur,old,names=transitions[index]
            delta=names_z(git(d,"diff-tree","--no-renames","--no-commit-id","-r","--name-only","-z","--ignore-submodules=all",old,cur))
            assert sorted(delta)==names,(slug,base,index)
        size=sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        assert size<8_000_000
    return dict(catalog=catalog,transitions=transitions,mode="git",metadata=dict(object_counts=types,pack_bytes=len(payload),
                pack_sha1=payload[-20:].hex(),transient_disk_bytes=size,git_cli_comparisons=min(3,len(transitions))))

def fallback(slug,base,cause):
    try:
        r=requests.get(f"https://api.github.com/repos/{slug}/git/trees/{base}",params={"recursive":1},timeout=30)
        r.raise_for_status();body=r.json()
        assert not body.get("truncated"),"truncated tree"
        paths=sorted(x["path"] for x in body["tree"] if x["type"]=="blob")
        return dict(catalog=paths,transitions=[],mode="catalog_only",metadata=dict(git_failure=cause,tree_sha=body["sha"]))
    except (ValueError,OSError,AssertionError) as exc:
        return dict(catalog=[],transitions=[],mode="no_catalog",metadata=dict(git_failure=cause,tree_failure=str(exc)[:160]))
