"""Strictly separate issue/ancestry collection, prediction, and post-seal fix scoring."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import csv
import gzip
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen


HERE = Path(__file__).resolve().parent
SCRATCH = Path("D:/CodexResearch/x20-r64-bugsjs")
PIN = "7abbad3e4df12cd5294110bb5db11b7d5bc758a6"
RAW = f"https://raw.githubusercontent.com/BugsJS/bug-dataset/{PIN}/"
PROTOCOL = "5940e782dccaee1ada32558c0286d299a31a5d8388c06d739af36713258f5ba0"
SECURITY = re.compile(r"\b(?:security|insecure|cve(?:-\d+)?|vulnerab\w*|exploit\w*|attack(?:er)?s?|denial.of.service|redos|ddos|xss|csrf|ssrf|rce|sql.injection|command.injection|code.injection|cross.site|credential\w*|password\w*|bypass\w*|privilege\w*|authenti\w*|authori[sz]\w*|prototype.pollution|directory.traversal|path.traversal|dos.attack|malicious|malware|exfiltrat\w*|buffer.overflow|poison\w*|shellcode|remote.code.exec\w*|sandbox.escape|unsafe.deserial\w*|arbitrary.code.exec\w*|brute.force|timing.attack)\b",re.I)
FILENAME = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Za-z]:)?[A-Za-z0-9_@.+\\/~-]+\.(?:[cm]?jsx?|tsx?|json|md|yaml|yml|html?|css|scss|coffee|jade|ejs|hbs|sh|txt|xml|styl)(?![A-Za-z0-9_])",re.I)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    if isinstance(path,str):
        path=HERE/path
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(name,obj,verify=False):
    path=HERE/name
    zipped=path.suffix==".gz"
    raw=(json.dumps(obj,sort_keys=True,indent=None if zipped else 2,
                    separators=(",",":") if zipped else None)+"\n").encode()
    if verify:
        stored=path.read_bytes()
        assert (gzip.decompress(stored) if zipped else stored)==raw,name
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if zipped else raw)


def tokens(text):
    text=re.sub(r"(?<=[a-z0-9])(?=[A-Z])"," ",text)
    return [s for s in re.findall("[a-z0-9]+",text.lower()) if len(s)>1]


def varint(raw,i):
    v=shift=0
    while True:
        byte=raw[i]; i+=1
        v|=(byte&127)<<shift
        if byte<128: return v,i
        shift+=7


def fields(raw):
    """Decode only the varint and length-delimited fields of the pinned project.proto."""
    values=defaultdict(list)
    i=0
    while i<len(raw):
        tag,i=varint(raw,i)
        value,i=varint(raw,i)
        if tag%8==2:
            end=i+value
            assert end<=len(raw)
            value=raw[i:end]; i=end
        else:
            assert tag%8==0
        values[tag>>3].append(value)
    return values


def field(values,key,default=b""):
    return values.get(key,[default])[0]


def stamp(text):
    for fmt in ("%Y-%m-%d %H:%M:%S %z","%a %b %d %H:%M:%S %Y %z"):
        try: return datetime.strptime(text,fmt).timestamp()
        except ValueError: pass
    try: return datetime.fromisoformat(text.replace("Z","+00:00")).timestamp()
    except ValueError: return None


def load_raw(path):
    with urlopen(RAW+path,timeout=60) as f: return f.read()


def inventory():
    listing=load_raw("Projects.csv")
    manifest={}
    excluded={}
    sources={"Projects.csv":digest(listing)}
    for entry in csv.DictReader(StringIO(listing.decode()),delimiter=";"):
        project=entry["Name"]
        url=entry["Repository url"]
        name=f"Projects/{project}/{project}_issues.bin"
        data=load_raw(name)
        sources[name]=digest(data)
        pool=defaultdict(list)
        reasons=Counter()
        grouped=defaultdict(list)
        for message in fields(data)[3]:
            bug=fields(message)
            grouped[field(bug,1)].append(bug)
        for number,related in grouped.items():
            bug=min(related,key=lambda b:(field(b,3),field(b,2)))
            q=f"{project}/{number}"
            text=field(bug,5).decode("utf-8").strip()
            fix=fields(field(bug,6))
            issue_date=field(bug,3).decode()
            fix_date=field(fix,2).decode()
            a,b=stamp(issue_date),stamp(fix_date)
            reason=None
            if not text: reason="empty_description"
            elif any(SECURITY.search(field(b,5).decode("utf-8")) for b in related): reason="safety_scope"
            elif re.search(r"(?m)^(?:diff --git |@@ [-+]\d)",text): reason="literal_diff"
            elif a is not None and b is not None and a>b: reason="issue_after_fix"
            if reason:
                excluded[q]=reason; reasons[reason]+=1
                continue
            mentions=sorted(set(x.group(0).replace(chr(92),"/") for x in FILENAME.finditer(text)))
            bucket="mentions" if mentions else "no_mentions"
            key=digest(("r64-bugsjs-v1/"+q).encode())
            pool[bucket].append((key,q,dict(project=project,number=number,issue=field(bug,2),url=url,
                associated_reports=len(related),original_fix=field(fix,1).decode(),opened=issue_date,fix_date=fix_date,
                comparable_dates=a is not None and b is not None,description_sha256=digest(text.encode()),
                terms=sorted(set(tokens(text))),mentions=mentions,layer=bucket)))
        chosen={}
        for group,limit in (("mentions",12),("no_mentions",6)):
            values=sorted(pool[group])
            chosen.update({q:r for _,q,r in values[:limit]})
            for _,q,_ in values[limit:]: excluded[q]="quota_"+group
        refs=subprocess.check_output(["git","ls-remote","--tags",url,"refs/tags/Bug-*"],timeout=90).decode()
        tag_map={}
        for line in refs.splitlines():
            sha,name=line.split()
            tag_map[name.removeprefix("refs/tags/")]=sha
        for q,row in chosen.items():
            n=row["number"]
            for field_name,suffix in (("tag_bug",""),("tag_fix","-fix")):
                tag=f"Bug-{n}{suffix}"
                row[field_name]=tag_map.get(tag+"^{}",tag_map.get(tag))
            manifest[q]=row
        print(project,len(chosen),dict(reasons),flush=True)
    return dict(revision=PIN,source_sha256=sources,selected=manifest,excluded=excluded)


def git(repo,*args,body=None):
    cmd=["git","-C",str(repo),*args]
    p=subprocess.run(cmd,input=body,capture_output=True,timeout=120,
                     env={**os.environ,"GIT_TERMINAL_PROMPT":"0","GIT_LFS_SKIP_SMUDGE":"1"})
    if p.returncode: raise RuntimeError(f"Git {args[0]}: "+p.stderr.decode("utf8","replace")[-440:])
    return p.stdout


def tree(repo,base):
    files=[]
    for row in git(repo,"ls-tree","-r","-z",base).rstrip(b"\0").split(b"\0"):
        key,path=row.split(b"\t",1)
        if key.split()[1]==b"blob":
            files.append(path.decode("utf-8","surrogateescape"))
    return sorted(files)


def events(repo,base):
    revs=git(repo,"rev-list","--first-parent","-n","65",base).decode().splitlines()
    assert revs and revs[0]==base
    if len(revs)==1: return [],base
    raw=BytesIO(git(repo,"cat-file","--batch",body=("\n".join(revs[:-1])+"\n").encode()))
    for cur,parent in zip(revs,revs[1:]):
        name,kind,n=raw.readline().split()
        meta=raw.read(int(n)); assert raw.read(1)==b"\n" and name.decode()==cur and kind==b"commit"
        assert next(s for s in meta.split(b"\n\n")[0].splitlines() if s.startswith(b"parent ")).split()[1].decode()==parent
    request="".join(f"{r} {p}\n" for r,p in zip(revs,revs[1:])).encode()
    listing=git(repo,"diff-tree","--stdin","-r","-m","--always","--no-renames","--diff-filter=AMT",
                "--name-only","-z",body=request)
    marks=set(revs[:-1]); past={}
    for s in listing.rstrip(b"\0").split(b"\0"):
        value=s.decode("utf-8","surrogateescape")
        if value in marks:
            assert value not in past
            bucket=past[value]=[]
        else: bucket.append(value)
    assert list(past)==revs[:-1]
    return [[sha,len(paths),sorted(paths) if 2<=len(paths)<=20 else []] for sha,paths in past.items()],revs[-1]


def process(phase):
    manifest=read("inventory.json.gz")["selected"]
    projections=read("source.json.gz")["rows"] if phase=="labels" else {}
    if phase=="labels":
        seal=read("seal.json")
        assert seal["source"]==digest((HERE/"source.json.gz").read_bytes())
        assert seal["ranks"]==digest((HERE/"ranks.json.gz").read_bytes())
    all_rows={}; failures={}; volumes={}
    SCRATCH.mkdir(exist_ok=True,parents=True)
    projects=sorted({r["project"] for r in manifest.values()})
    for project in projects:
        qs=[q for q,r in manifest.items() if r["project"]==project and (phase!="labels" or q in projections)]
        if not qs: continue
        with TemporaryDirectory(dir=SCRATCH,prefix="r64-") as work:
            folder=Path(work)
            git(folder,"init","--bare","--quiet")
            git(folder,"remote","add","origin",manifest[qs[0]]["url"])
            git(folder,"config","remote.origin.promisor","true")
            git(folder,"config","remote.origin.partialclonefilter","blob:none")
            git(folder,"config","gc.auto","0")
            for q in sorted(qs):
                try:
                    row=manifest[q]
                    if not (row["tag_bug"] and row["tag_fix"]):
                        raise ValueError("unavailable benchmark tag")
                    if shutil.disk_usage(folder).free < 70*1024**2: raise OSError("disk budget")
                    if phase=="source":
                        git(folder,"fetch","--quiet","--depth=66","--no-tags","--filter=blob:none","origin",row["tag_bug"])
                        base=git(folder,"rev-parse",row["tag_bug"]+"^1").decode().strip()
                        past,boundary=events(folder,base)
                        all_rows[q]=dict(base=base,tree=tree(folder,base),past=past,boundary=boundary)
                    else:
                        base=projections[q]["base"]
                        git(folder,"fetch","--quiet","--depth=12","--no-tags","--filter=blob:none",
                            "origin",base,row["tag_fix"])
                        git(folder,"merge-base","--is-ancestor",base,row["tag_fix"])
                        diff=git(folder,"diff","--no-renames","--name-only","-z",base,row["tag_fix"])
                        names=sorted(v.decode("utf-8","surrogateescape") for v in diff.split(b"\0") if v)
                        if not names: raise ValueError("empty clean fix")
                        all_rows[q]=names
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as err:
                    failures[q]=str(err)
            volumes[project]=sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
        print(phase,project,sum(q in all_rows for q in qs),len(qs),"scratch:",volumes[project],flush=True)
    return dict(rows=all_rows,failures=failures,project_tmp_bytes=volumes)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=("inventory","source","labels"))
    args=parser.parse_args()
    assert digest((HERE/"PROTOCOL_RU.md").read_bytes())==PROTOCOL
    if args.phase=="inventory":
        write("inventory.json.gz",inventory())
    else:
        write(args.phase+".json.gz",process(args.phase))


if __name__=="__main__":
    main()
