"""Turn verified SWE-agent editor observations into target-free candidate orders. Tool code is never executed."""
import gzip
import hashlib
import importlib.util
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request,urlopen

HERE=Path(__file__).resolve().parent
PARENT=HERE.parent
sys.path.insert(0,str(PARENT))
from catalog import digest,packed
from ranking import prepare,features,orders
from trees import CACHE,cohort
from protect.replay import ordered

RULES=("recency","path","recency_path","one_protected","all_protected","protected_placebo")
PARSERSRC=HERE.parents[2]/"graph_memory_round57/agent_trace/extract.py"
def load_editor():
    spec=importlib.util.spec_from_file_location("replication_editor",PARSERSRC)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def canon(obj):
    return json.dumps(obj,separators=(",",":"),sort_keys=True).encode()


def rank_arrays(q):
    orig=orders(q)
    grouped,_,_,_=ordered(q)
    assert grouped[0]==orig[2] and grouped[1]==orig[3]
    return (orig[0],orig[1],*grouped)


def source_windows(task):
    issue,actor,repo,src,ref=task
    url="https://swe-bench-submissions.s3.amazonaws.com/"+src["key"]
    for attempt in range(3):
        try:
            with urlopen(Request(url,headers={"User-Agent":"file-nav-research/1"}),timeout=30) as resp:
                raw=resp.read(src["size"]+1)
            assert len(raw)==src["size"] and hashlib.md5(raw).hexdigest()==src["etag"] and digest(raw)==ref["sha256"]
            break
        except (OSError,ValueError,AssertionError) as e:
            if attempt==2:
                return issue,actor,[],dict(error=type(e).__name__)
            time.sleep(attempt+1)
    editor=load_editor()
    checked=editor.project(raw,repo)[0]
    saved=ref["events"]
    traj=json.loads(raw)["trajectory"]
    assert len(traj)==len(checked)==len(saved)
    captures=[]; token_ids={}; nwin=0
    for i,(step,window,existing) in enumerate(zip(traj,checked,saved)):
        good=len(window)==3
        assert good==(existing[0] in ("open","window"))
        if not good:
            continue
        command,anchor,lines=window
        assert (existing[0]=="open")==(command=="open")
        assert token_ids.setdefault(anchor,existing[1])==existing[1] and len(set(token_ids.values()))==len(token_ids)
        nwin+=1
        if captures and captures[-1][2]==anchor:
            continue
        output=step["observation"]
        head=editor.HEADER.search(output)
        pairs=[(int(m[1]),m[2]) for line in output[head.end():].splitlines() if (m:=editor.LINE.fullmatch(line))]
        assert [p[0] for p in pairs]==[v[0] for v in lines]
        body="\n".join(str(num)+"\t"+s for num,s in pairs)
        captures.append((i,command,anchor,body))
    return issue,actor,captures,dict(sha256=ref["sha256"],etag=src["etag"],step_count=len(traj),window_count=nwin,visits=len(captures),
                                      object_key=src["key"],bytes=src["size"])


def main():
    roster=cohort()
    old=json.load(gzip.open(HERE.parents[1]/"transfer/events.json.gz","rt"))
    reference={(r["issue"],r["actor"]):r for r in old}
    studies=[(i,a,t["repo"],s,reference[i,a]) for i,t in sorted(roster.items()) for a,s in sorted(t["models"].items())]
    cats={c["base"]:c for row in json.load(gzip.open(HERE/"catalogs.json.gz","rt")) for c in row.get("catalogs",[])}
    receipts=[];observed={}; aliases={};n=0;h=hashlib.sha256()
    outname=HERE/"predictions.jsonl.gz"
    with outname.open("wb") as file, gzip.GzipFile(fileobj=file,mode="wb",mtime=0,compresslevel=6,filename="") as out,ThreadPoolExecutor(5) as pool:
        for issue,actor,visits,receipt in pool.map(source_windows,studies):
            repo=roster[issue]["repo"];base=roster[issue]["base"]
            receipts.append(dict(issue=issue,actor=actor,repo=repo,base=base,**receipt))
            cat=cats.get(base)
            if cat:
                blob=(CACHE/(base+".paths.gz")).read_bytes()
                assert digest(blob)==cat["bytes_sha256"]
                paths=json.loads(gzip.decompress(blob))
            else:
                paths=[]
            index={p:i for i,p in enumerate(paths)}
            pathset=set(paths)
            ft={p:features(p) for p in paths}
            history=[]; sequence=[]
            for j,(step,command,anchor,body) in enumerate(visits):
                aid=index.setdefault(anchor,len(index))
                ft.setdefault(anchor,features(anchor))
                sequence.append([step,command,aid])
                history.append(anchor)
                if j+1==len(visits):
                    continue
                q=prepare(anchor,body,history,pathset,index,ft) if cat else dict(seen=[],path=[],lex=[],edges=[],placebo=[])
                arr=rank_arrays(q)
                assert aid not in q["lex"] and all(len(a)==len(q["lex"]) for a in arr)
                h.update(canon([issue,actor,step,arr])+b"\n")
                q.update(issue=issue,actor=actor,repo=repo,base=base,source_step=step,anchor=aid,anchor_in_catalog=anchor in pathset,
                         catalog_size=len(paths),catalog_ok=bool(cat),visit=j)
                out.write(canon(q)+b"\n");n+=1
            key=issue+"/"+actor
            observed[key]=sequence
            aliases[key]={v:p for p,v in index.items() if v>=len(paths)}
    (CACHE/"observed.json.gz").write_bytes(packed(observed))
    (CACHE/"off_catalog_paths.json.gz").write_bytes(packed(aliases))
    (HERE/"receipts.json.gz").write_bytes(packed(receipts))
    seal=dict(rules=RULES,queries=n,objects=len(receipts),source_errors=sum("error" in r for r in receipts),
              predictions_sha256=digest(outname.read_bytes()),ranking_arrays_sha256=h.hexdigest(),receipts_sha256=digest((HERE/"receipts.json.gz").read_bytes()),
              observations_sha256=digest((CACHE/"observed.json.gz").read_bytes()),catalog_sha256=digest((HERE/"catalogs.json.gz").read_bytes()),
              protocol_sha256=digest((HERE/"PROTOCOL_RU.md").read_bytes()))
    (HERE/"prediction_seal.json").write_text(json.dumps(seal,indent=2)+"\n",encoding="utf8")
    print("Frozen",n,"prefixes,",seal["objects"],"actors; errors",seal["source_errors"],"hash",h.hexdigest(),flush=True)


if __name__=="__main__":
    main()
