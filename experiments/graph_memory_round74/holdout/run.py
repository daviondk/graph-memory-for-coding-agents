"""Chronological transfer using exactly the retention stream decoder and tokenization."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import tempfile
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"retention"))
import replay as early
from replay import BASE, SOTA, SENSITIVE, Memory, pack, first_user, extract, feedback, pl, json, gzip

ARMS=("frequency","fifo2","archive","mix_fifo","mix_recent")
def digest(data):
    return sha256(data).hexdigest()
def save(name,value,verify):
    raw=pack(value);file=HERE/name
    if verify:assert gzip.decompress(file.read_bytes())==raw,name
    else:file.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0))
def load(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))
def get_roster(base):
    manifest=json.loads((base/"memory-stage-fetch/source-manifest.json").read_bytes())
    assert manifest["sha"]=="11164976b4f920cdb0d0cd570ca572e49acea1e8"
    metadata=pl.scan_parquet(base/"benchmark/test.parquet").select("instance_id","repo","language").collect()
    groups={};test_ids=set()
    for iid,repo,lang in metadata.iter_rows():
        key=(lang.lower(),repo.replace("/","__").lower())
        groups.setdefault(key,(repo,set()))[1].add(int(iid.rsplit("-",1)[1]))
        test_ids.add(iid.lower())
    assert len(test_ids)==111 and len(groups)==90
    rows=defaultdict(list);counts=Counter()
    for m in manifest["siblings"]:
        path=m["rfilename"];z=path.split("/")
        if len(z)!=5 or z[0]!="history" or not path.endswith(".traj.json"):continue
        k=(z[1].lower(),z[2].lower())
        if k not in groups or m["size"]>64_000_000:continue
        repo,bounds=groups[k];iid=z[3];pr=int(iid.rsplit("-",1)[1])
        if pr>=max(bounds):continue
        counts["strictly_before_latest_pre_exclusion"]+=1
        if iid.lower() in test_ids or pr in bounds:
            counts["official_excluded"]+=1;continue
        phase="late" if min(bounds)<pr<max(bounds) else "warm"
        counts[phase]+=1
        rows[repo].append((pr,iid,path,m["size"],phase))
    for group in rows.values():
        group.sort()
        assert len({r[0] for r in group})==len(group)
    return rows,dict(counts)
def mix(a,b):
    joint=[]
    for source in (a,b,a):
        new=next((x for x in source if x not in joint),None)
        if new is not None:joint.append(new)
    assert len(joint)==len(a)==len(b) and joint[:1]==a[:1]
    return joint
def run(base,verify):
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(base/"scripts")]
    from policy import valid
    ranks=[];labels=[];ledger=[];storage={};chain="0"*64
    paths={}
    def anon(p):
        key=digest(p.encode())[:16];v=paths.setdefault(key,p);assert v==p
        return key
    groups,meta=get_roster(base)
    # No late request is possible in a repo without an eligible late record. All
    # warm records are retained in the cohort ledger, but such logs need not be opened.
    with tempfile.TemporaryDirectory(dir=HERE) as tmp,open(Path(tmp)/"prior-commitments","wb") as out:
        for repo,objs in sorted(groups.items()):
            mem=Memory();has_late=any(r[4]=="late" for r in objs)
            for pr,iid,rel,size,phase in objs:
                path=base/"benchmark"/rel
                if not has_late:
                    ledger.append([repo,iid,phase,"no-late-repo"]);continue
                if repo.lower()=="aquasecurity/tfsec" or SENSITIVE.search(repo):
                    ledger.append([repo,iid,phase,"topic-project"]);continue
                if not path.is_file() or path.stat().st_size!=size:
                    ledger.append([repo,iid,phase,"missing-or-size"]);continue
                content,status=first_user(path)
                if content is not None:words,status=extract(content)
                if status!="ok":
                    ledger.append([repo,iid,phase,status]);continue
                if phase=="late":
                    predicted,costs=mem.predict(words)
                    pop=predicted["frequency"];limited=predicted["fifo2"];full=predicted["archive"]
                    recent=sorted(mem.counter,key=lambda k:(-mem.last[k],k))[:3]
                    ranking=[pop,limited,full,mix(pop,limited),mix(pop,recent)]
                    # The implementation also calls the R74 evaluator's unused arms.
                    # Counts below reflect the information required by each registered arm.
                    budgets=[costs["frequency"],costs["fifo2"],costs["archive"],costs["fifo2"],costs["frequency"]]
                    rec=[repo,iid,digest(pack(words))[:16],len(mem.counter),[[anon(k) for k in a] for a in ranking],budgets]
                    chain=digest(bytes.fromhex(chain)+pack(rec))
                    out.write((chain+"\n").encode());out.flush()
                    ranks.append(rec)
                observed,status=feedback(path,valid)
                if phase=="late":
                    known=sum(key in mem.counter for key in observed)
                    labels.append([iid,[anon(p) for p in observed],known])
                mem.write(pr,words,observed)
                ledger.append([repo,iid,phase,status])
            if has_late:
                _,end=mem.predict(["unused"])
                storage[repo]=dict(paths=len(mem.counter),cards={m:end[m] for m in ("frequency","fifo2","archive")})
    assert len(ledger)==sum(meta[k] for k in ("warm","late"))
    meta["repos_with_late_metadata"]=len(storage)
    save("predictions.json.gz",dict(rows=ranks,arms=ARMS,chain=chain),verify)
    save("feedback.json.gz",labels,verify);save("ledger.json.gz",dict(meta=meta,rows=ledger),verify)
    save("storage.json.gz",storage,verify)
    print("sealed",len(ranks),"from",meta,"chain",chain,flush=True)
    print("late statuses",dict(Counter(z[3] for z in ledger if z[2]=="late")))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=BASE)
    p.add_argument("--verify",action="store_true");args=p.parse_args();run(args.base,args.verify)
