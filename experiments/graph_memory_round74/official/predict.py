"""Unchanged holdout controls on assigned official questions, without official labels."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"holdout"))
import run as protocol
from run import BASE,SOTA,Memory,ARMS,get_roster,mix,first_user,extract,feedback,SENSITIVE,pack,digest,pl,json,gzip
from replay import WORDS

def write(name,value,verify):
    raw=pack(value);file=HERE/name
    if verify:assert gzip.decompress(file.read_bytes())==raw,name
    else:file.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0))
def load(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))
def run(base,verify):
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(base/"scripts")]
    from policy import valid
    # The four allowed question columns are the only official fields projected in this process.
    official=pl.scan_parquet(base/"benchmark/test.parquet").select("instance_id","repo","language","problem_statement").collect()
    groups,meta=get_roster(base)
    assigned=defaultdict(list)
    for iid,repo,lang,issue in official.iter_rows():assigned[repo].append((int(iid.rsplit("-",1)[1]),iid,issue))
    assert len(assigned)==90 and len(official)==111
    hashed={}
    def anon(path):
        hh=digest(path.encode())[:16];s=hashed.setdefault(hh,path);assert s==path
        return hh
    predictions=[];ledger=[];storage={}
    for repo,target in sorted(assigned.items()):
        mem=Memory();hist=groups.get(repo,[])
        collected=0
        for num,iid,issue in sorted(target):
            while collected<len(hist) and hist[collected][0]<num:
                pr,sid,rel,size,phase=hist[collected];collected+=1
                path=base/"benchmark"/rel
                if repo.lower()=="aquasecurity/tfsec" or SENSITIVE.search(repo):
                    ledger.append([repo,sid,"topic-project"]);continue
                if not path.is_file() or path.stat().st_size!=size:
                    ledger.append([repo,sid,"missing-or-size"]);continue
                content,status=first_user(path)
                if content is not None:words,status=extract(content)
                if status!="ok":
                    ledger.append([repo,sid,status]);continue
                paths,status=feedback(path,valid)
                mem.write(pr,words,paths);ledger.append([repo,sid,status])
            assert all(p<num for p in mem.last.values())
            assert collected==len(hist) or hist[collected][0]>num
            status="ok"
            if repo.lower()=="aquasecurity/tfsec" or SENSITIVE.search(repo):status="topic-project"
            elif not issue or not isinstance(issue,str):status="empty"
            elif SENSITIVE.search(issue):status="topic-skipped"
            words=WORDS.findall(issue.lower())[:80] if status=="ok" else []
            if not words and status=="ok":status="empty"
            if status=="ok":
                r,cost=mem.predict(words)
                freq=r["frequency"];text=r["fifo2"];full=r["archive"]
                rec=sorted(mem.counter,key=lambda k:(-mem.last[k],k))[:3]
                rank=dict(zip(ARMS,(freq,text,full,mix(freq,text),mix(freq,rec)),strict=True))
                costs={a:cost[{"mix_fifo":"fifo2","mix_recent":"frequency"}.get(a,a)] for a in ARMS}
            else:
                rank={a:[] for a in ARMS};costs={a:[0]*4 for a in ARMS}
            predictions.append(dict(id=iid,repo=repo,status=status,query_tokens=len(words),query_hash=digest(pack(words))[:16],
                    pool=sorted(anon(k) for k in mem.counter),arms={a:[anon(k) for k in v] for a,v in rank.items()},
                    cost=costs,history_seen=collected,history_latest=hist[collected-1][0] if collected else None))
        assert collected==len(hist)
        _,last_cost=mem.predict(["unused"])
        storage[repo]=dict(paths=len(mem.counter),cards={m:last_cost[m] for m in ("frequency","fifo2","archive")})
    assert len(predictions)==111 and len(ledger)==2449
    assert {x["id"].lower() for x in predictions}.isdisjoint({i.lower() for r,i,k in ledger})
    write("predictions.json.gz",dict(arms=ARMS,rows=predictions),verify)
    write("history-ledger.json.gz",dict(meta=meta,rows=ledger),verify)
    write("storage.json.gz",storage,verify)
    print("sealed",len(predictions),digest(pack(predictions)),dict(Counter(r["status"] for r in predictions)))
    print("history",len(ledger),dict(Counter(k for r,i,k in ledger)))
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--base",type=Path,default=BASE)
    cli.add_argument("--verify",action="store_true");args=cli.parse_args();run(args.base,args.verify)
