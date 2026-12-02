"""Independent, bounded read-only screen of the 81 source traces. Never executes trace content."""
from collections import Counter, defaultdict
from datetime import datetime
import gzip
from hashlib import sha1,sha256
import json
from pathlib import Path
import re
import shlex
import sys
from inventory import BASE,HERE,addr,checksum_key

CONTROL = re.compile(r"[<>|;&\n\r$\x60]")
CD = re.compile(r"^cd\s+(\S+)\s*&&\s*(.+)$",re.S)
RUNNERS = {
    "pytest":(("pytest",),("py.test",),("python","-m","pytest"),("python3","-m","pytest")),
    "unittest":(("python","-m","unittest"),("python3","-m","unittest")),
    "go":(("go","test"),), "cargo":(("cargo","test"),), "maven":(("mvn","test"),("./mvnw","test")),
    "gradle":(("gradle","test"),("./gradlew","test")),
    "js":(("npm","test"),("npm","run","test"),("pnpm","test"),("yarn","test"),("npx","jest"),("npx","vitest","run"),("node","--test")),
    "rspec":(("bundle","exec","rspec"),)
}
EMPTY = re.compile(r"no tests (?:were |to |found|ran)|no test files|ran 0 tests?\b|tests? run:\s*0\b|\b0 passing\b|no tests collected|tests (?:are )?skipped|test task.*no.source|(?:^|\n)\s*# tests 0\b",re.I)
FAIL = re.compile(r"\b(?:[1-9]\d* (?:failed|errors?)|failed\s*=\s*[1-9]\d*|failures:\s*[1-9]\d*|errors:\s*[1-9]\d*)\b|\bBUILD FAILURE\b",re.I)


def kind(cmd):
    # Shell syntax or an unknown wrapper is intentionally unclassified.
    if CONTROL.search(cmd):return None
    try: args=shlex.split(cmd)
    except ValueError:return None
    while args and re.fullmatch(r"[A-Za-z_]\w*=.*",args[0]):args.pop(0)
    if set(args)&{"--version","-V","--help","-h","--co","--collect-only","--listTests","--list","--no-run","--if-present","--passWithNoTests","--dry-run","-DskipTests"}:return None
    return next((key for key,starts in RUNNERS.items() if any(tuple(args[:len(x)])==x for x in starts)),None)


def evidence(label, output):
    if not isinstance(output,str):return "non_text"
    if FAIL.search(output):return "failure_marker"
    if EMPTY.search(output):return "zero_or_skipped_marker"
    rules={
        "pytest":r"\b[1-9]\d* passed\b",
        "unittest":r"Ran [1-9]\d* tests?\b[\s\S]{0,150}\bOK\b",
        "go":r"(?:^|\n)--- PASS:|(?:^|\n)PASS\s*(?:\n|$)",
        "cargo":r"test result:\s*ok\.\s*[1-9]\d* passed",
        "maven":r"Tests run:\s*[1-9]\d*\s*,\s*Failures:\s*0\s*,\s*Errors:\s*0",
        "gradle":r"[1-9]\d* tests? completed",
        "js":r"\b[1-9]\d* (?:passed|passing)\b|(?:^|\n)\s*# pass [1-9]\d*\b",
        "rspec":r"\b[1-9]\d* examples?,\s*0 failures?\b"
    }
    return "positive_count_or_verbose_pass" if re.search(rules[label],output,re.I) else "unresolved_text"


def timestamp(m):
    t=(m.get("extra") or {}).get("timestamp")
    if type(t) in (float,int):return float(t)
    if isinstance(t,str):
        try:return datetime.fromisoformat(t.replace("Z","+00:00")).timestamp()
        except (ValueError,OSError):pass
    return None


def analyze(messages, slug):
    n=Counter(); test=Counter(); sessions=set()
    ids=Counter();replies=defaultdict(list)
    for i,m in enumerate(messages):
        if m.get("role")=="assistant":
            for call in m.get("tool_calls") or []:ids[call.get("id")]+=1
        if m.get("role")=="tool":replies[m.get("tool_call_id")].append(i)
    for i,m in enumerate(messages):
        if m.get("role")!="assistant":continue
        calls=m.get("tool_calls") or []
        if not calls:continue
        n["assistant_with_calls"]+=1
        if len(calls)!=1:
            n["parallel_calls"]+=len(calls)
            continue
        call=calls[0]; tid=call.get("id"); f=call.get("function") or {}
        if not tid or ids[tid]!=1 or len(replies[tid])!=1 or f.get("name")!="bash":continue
        j=replies[tid][0]
        if j<=i or any(x.get("role")=="assistant" for x in messages[i+1:j]):continue
        n["unique_same_turn"]+=1
        if j!=i+1:
            n["legal_nonadjacent"]+=1
            continue
        n["unique_adjacent"]+=1
        obs=messages[j]; ext=obs.get("extra") or {}
        ts1,ts2=timestamp(m),timestamp(obs)
        if ts1 is not None and ts2 is not None:
            n["typed_timestamps"]+=1
            n["negative_elapsed"]+=ts2<ts1
        if type(ext.get("returncode")) is not int or ext["returncode"]!=0 or ext.get("exception") or ext.get("exception_info"):continue
        n["nonexception_rc0"]+=1
        args=f.get("arguments")
        try:
            if isinstance(args,str):args=json.loads(args)
            cmd=args["command"].strip()
        except (ValueError,TypeError,KeyError,AttributeError):continue
        prefix=CD.match(cmd)
        if prefix: folder=prefix[1].strip("'\"");cmd=prefix[2].strip()
        label=kind(cmd)
        if label:
            n["recognized_runner_rc0"]+=1
            marker=evidence(label,ext.get("raw_output"))
            test[(label,marker)]+=1;sessions.add(marker)
            if prefix and folder.startswith("/") and not any(folder==p or folder.startswith(p+"/") for p in ("/testbed","/"+slug)):
                n["test_explicit_foreign_root"]+=1
    return n,test,sessions


def check():
    inv=json.loads((HERE/"inventory.json").read_bytes())
    all_names={f for row in inv["repos"].values() for t in row for f in t["nearest"]}
    manifest=json.loads(gzip.decompress((HERE.parent/"manifest.json.gz").read_bytes()))
    candidates=[]
    for path,size,oid,lfs in manifest["items"]:
        key=path.split("/")[-2]
        if key in all_names and 0<=size<=512*1024:
            candidates.append((sha256(("vibe74/"+path).encode()).hexdigest(),key,path,size,oid,lfs))
    used=0;selected=[];total=Counter();test=Counter(); by_session=Counter()
    for _,key,path,size,oid,lfs in sorted(candidates):
        if used+size>24*1024**2:continue
        used+=size; selected.append(key)
        raw=(BASE/path).read_bytes()
        assert len(raw)==size
        assert (sha256(raw).hexdigest()==lfs if lfs else sha1(b"blob "+str(size).encode()+b"\0"+raw).hexdigest()==oid)
        doc=json.loads(raw);messages=doc.get("messages") if isinstance(doc,dict) else doc
        n,t,tags=analyze(messages,addr(key)[0][1])
        total.update(n);test.update(t);by_session.update(tags)
    assert checksum_key(selected)==inv["small_ids_sha256"] and used==inv["nearest_bytes"]
    return dict(sha_verified=len(selected),bytes=used,counts=dict(total),test_outcomes={"/".join(k):v for k,v in test.items()},
                sessions_with_outcome=dict(by_session))


if __name__=="__main__":
    result=check()
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"paired-screen.json"
    if "--verify" in sys.argv:assert file.read_bytes()==data
    else:file.write_bytes(data)
    print(result)

