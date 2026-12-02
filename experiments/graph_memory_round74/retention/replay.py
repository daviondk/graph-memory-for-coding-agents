"""Causal replay of historical submitted-path writing rules. Never executes trajectory code."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
import mmap
from pathlib import Path
import re
import sys
import tempfile

import orjson
import polars as pl

HERE = Path(__file__).resolve().parent
BASE = Path("D:/CodexResearch/x20-official-vibe/VibeMemBench")
SOTA = HERE.parents[1] / "sota_round"
MODES = ("frequency", "last1", "fifo2", "diverse2", "archive")
HASH = lambda b: sha256(b).hexdigest()
SCHEMA = "1"
SENSITIVE = re.compile(r"(?i)\b(?:securit(?:y|ies)|cybersecurity|vulnerab[a-z]*|exploit\w*|attack(?:s|er|ers)?|malware|ransomware|backdoor|injection|cve[- ]?\d+|weapon\w*|bypass(?:es|ed|ing)?|privilege escalation|unsafe deserializ\w*|denial of service|path traversal|remote code execution|cross.site scripting|xss|ssrf|csrf|unauthori[sz]ed|penetration test\w*)\b")
TAG = r"pr_description|issue_description|problem_statement|issue|task"
OPEN = re.compile(r"<("+TAG+r")\s*>",re.I)
CLOSE = re.compile(r"</("+TAG+r")\s*>",re.I)
PLAIN = re.compile(r"(?im)^[ \t]*#{0,5}[ \t]*(?:Issue(?: description)?|Problem statement|Task description)[ \t]*:?[ \t]*\r?\n(.*?)^[ \t]*#{0,5}[ \t]*(?:Instructions|Task Instructions|Workflow)[ \t]*:?[ \t]*\r?$",re.S)
WORDS = re.compile(r"[a-z][a-z0-9]+")
STRUCT = re.compile(rb'"(?:\\.|[^"\\])*+"|[{}\[\]]')
ROOT_FIRST = re.compile(rb'\s*{\s*"messages"\s*:\s*\[')
def pack(x):
    return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()
def save(name,x,verify):
    raw=pack(x)
    path=HERE/name
    if verify:
        assert gzip.decompress(path.read_bytes())==raw,name
    else:
        path.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0))
def load(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))
def get_roster(base):
    meta=json.loads((base/"memory-stage-fetch/source-manifest.json").read_bytes())
    assert meta["sha"]=="11164976b4f920cdb0d0cd570ca572e49acea1e8"
    floors={}
    official=pl.scan_parquet(base/"benchmark/test.parquet").select("instance_id","repo","language").collect()
    for iid,repo,lang in official.iter_rows():
        key=(lang.lower(),repo.replace("/","__").lower())
        num=int(iid.rsplit("-",1)[1])
        floors[key]=(repo,min(floors.get(key,(None,num))[1],num))
    groups=defaultdict(list)
    for x in meta["siblings"]:
        path=x["rfilename"];pieces=path.split("/")
        if len(pieces)!=5 or pieces[0]!="history" or not path.endswith(".traj.json"):continue
        key=(pieces[1].lower(),pieces[2].lower())
        if key not in floors or x["size"]>64_000_000:continue
        repo,bound=floors[key];iid=pieces[3];num=int(iid.rsplit("-",1)[1])
        if num<bound:groups[repo].append((num,iid,path,x["size"]))
    assert len(groups)==90 and sum(map(len,groups.values()))==1937
    for rows in groups.values():
        rows.sort()
        assert len(set(z[0] for z in rows))==len(rows)
    return groups
def first_user(file):
    # This projection stops structurally at the first user object. Later messages are
    # not deserialized. Minified roots with any other first key are not guessed.
    if not file.exists():return None,"missing"
    with file.open("rb") as stream,mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as raw:
        prefix=raw[:min(512,len(raw))]
        start=ROOT_FIRST.match(prefix)
        if start:cursor=start.end()
        elif prefix.lstrip().startswith(b"["):cursor=prefix.index(b"[")+1
        else:
            indent=re.match(rb'\s*\{[ \t]*\r?\n([ \t]+)"',prefix)
            if not indent:return None,"unknown-root"
            opener=re.compile(rb'(?m)^'+re.escape(indent.group(1))+rb'"messages"\s*:\s*\[').search(raw)
            if not opener:return None,"unknown-root"
            cursor=opener.end()
        while cursor<len(raw):
            while cursor<len(raw) and raw[cursor] in b" \t\r\n,":cursor+=1
            if cursor>=len(raw) or raw[cursor]!=123:break
            depth=0
            for el in STRUCT.finditer(raw,cursor):
                typ=raw[el.start()]
                if typ==34:continue
                depth+=1 if typ in b"{[" else -1
                if depth==0:
                    obj=orjson.loads(raw[cursor:el.end()]);cursor=el.end()
                    break
            else:return None,"invalid-json"
            if obj.get("role")=="user":
                content=obj.get("content")
                if isinstance(content,list):
                    content="\n".join(b.get("text","") for b in content if isinstance(b,dict) and b.get("type")=="text")
                if not isinstance(content,str):return None,"nontext"
                return content,"ok"
            if obj.get("role")!="system":return None,"unexpected-prelude"
        return None,"no-user"
def extract(raw):
    a=list(OPEN.finditer(raw));b=list(CLOSE.finditer(raw))
    if a or b:
        if len(a)!=1 or len(b)!=1 or a[0].group(1).lower()!=b[0].group(1).lower() or a[0].end()>b[0].start():
            return None,"ambiguous-wrapper"
        txt=raw[a[0].end():b[0].start()]
    else:
        secs=PLAIN.findall(raw)
        if len(secs)!=1:return None,"unknown-wrapper"
        txt=secs[0]
    txt=re.sub(r"^\s*Consider the following PR description:\s*","",txt,flags=re.I)
    if SENSITIVE.search(txt):return None,"topic-skipped"
    words=WORDS.findall(txt.lower())[:80]
    return (words,"ok") if words else (None,"empty")
def feedback(file,valid):
    obj=orjson.loads(file.read_bytes());messages=obj["messages"] if isinstance(obj,dict) else obj
    for m in reversed(messages):
        if not isinstance(m,dict) or m.get("role")!="exit":continue
        extra=m.get("extra")
        patch=extra.get("submission") if isinstance(extra,dict) else ""
        if not isinstance(patch,str) or not patch:patch=m.get("content")
        if not isinstance(patch,str) or not patch.strip():continue
        paths=set()
        for line in patch.splitlines():
            if line.startswith("+++ "):
                key=line[4:].split("\t")[0].removeprefix("b/")
                if valid(key):paths.add(key)
        return sorted(paths),"submitted" if paths else "no-production"
    return [],"unsubmitted"
class Memory:
    def __init__(self):
        self.counter=Counter()
        self.last={}
        self.refs={m:defaultdict(list) for m in MODES[1:]}
        self.terms={};self.length={}
    def write(self,number,words,paths):
        if not paths:return
        self.terms[number]=frozenset(words);self.length[number]=len(words)
        for key in paths:
            self.counter[key]+=1;self.last[key]=number
            for mode in MODES[1:]:
                prior=self.refs[mode][key]
                if mode=="last1":new=[number]
                elif mode=="fifo2":new=[number]+prior[:1]
                elif mode=="diverse2":
                    kept=min(prior,key=lambda j:(jac(self.terms[j],self.terms[number]),-j)) if prior else None
                    new=[number]+([kept] if kept is not None else [])
                else:new=[number]+prior
                self.refs[mode][key]=new
    def predict(self,words):
        similarity={}
        query=frozenset(words)
        def sim(i):
            if i not in similarity:similarity[i]=jac(self.terms[i],query)
            return similarity[i]
        scores={};costs={}
        for m in MODES:
            cards=self.refs.get(m,{})
            def key(p):
                grade=max((sim(i) for i in cards.get(p,())),default=0)
                return (-grade,-self.counter[p],-self.last[p],p)
            scores[m]=sorted(self.counter,key=key)[:3]
            refs=[j for group in cards.values() for j in group];uniq=set(refs)
            costs[m]=[len(refs),sum(self.length[i] for i in refs),len(uniq),sum(self.length[i] for i in uniq)]
        return scores,costs
def jac(a,b):
    return Fraction(len(a&b),len(a|b))
def run(base,verify):
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(base/"scripts")]
    from policy import valid
    ranks=[];labels=[];ledger=[];storage={};chain="0"*64
    pseudonyms={}
    def anon(path):
        hh=HASH(path.encode())[:16];old=pseudonyms.setdefault(hh,path)
        assert old==path
        return hh
    with tempfile.TemporaryDirectory(dir=HERE) as tmp,open(Path(tmp)/"prior-commitments","wb") as commit:
        for repo,rows in sorted(get_roster(base).items()):
            mem=Memory()
            for num,iid,source,size in rows:
                file=base/"benchmark"/source
                if repo.lower()=="aquasecurity/tfsec" or SENSITIVE.search(repo):
                    ledger.append([repo,iid,"topic-project"]);continue
                if not file.is_file() or file.stat().st_size!=size:
                    ledger.append([repo,iid,"missing-or-size"]);continue
                content,status=first_user(file)
                if content is not None:words,status=extract(content)
                if status!="ok":
                    ledger.append([repo,iid,status]);continue
                prediction,cost=mem.predict(words)
                ranked=[[anon(k) for k in prediction[m]] for m in MODES]
                rec=[repo,iid,HASH(pack(words))[:16],len(mem.counter),ranked,[cost[m] for m in MODES]]
                # Commit this query's five rankings before this session's exit can be inspected.
                chain=HASH(bytes.fromhex(chain)+pack(rec))
                commit.write((chain+"\n").encode());commit.flush()
                ranks.append(rec)
                observed,status=feedback(file,valid)
                known=sum(key in mem.counter for key in observed)
                labels.append([iid,[anon(p) for p in observed],known])
                ledger.append([repo,iid,status])
                mem.write(num,words,observed)
            _,cost=mem.predict(["unused"])
            storage[repo]=dict(paths=len(mem.counter),policies=[cost[m] for m in MODES])
    save("predictions.json.gz",dict(modes=MODES,rows=ranks,chain=chain),verify)
    save("feedback.json.gz",labels,verify);save("ledger.json.gz",ledger,verify);save("storage.json.gz",storage,verify)
    print("sealed",len(ranks),"from",len(ledger),"chain",chain,"statuses",dict(Counter(x[2] for x in ledger)),flush=True)
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--base",type=Path,default=BASE)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args();run(args.base,args.verify)
