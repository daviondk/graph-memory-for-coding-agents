"""Reconstruct genuine completed Claude Code search events, including evicted searches, on the frozen development panel."""
import argparse
import csv
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[2]
R65=EXP/"graph_memory_round65"
R64=EXP/"graph_memory_round64/trace_read"
sys.path.insert(0,str(HERE.parent))
from bank import name_oracle, read, store
sys.path.insert(0,str(R64))
spec=importlib.util.spec_from_file_location("original_claude_events",R65/"search/project.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
DATA=Path("D:/CodexResearch/x20-swe-context")
MAP=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")
PAR=DATA/"SWEContextBench_Lite_Experience.parquet"
CACHE=Path("D:/CodexResearch/x20-r65-navigation")


def build():
    import pyarrow.parquet as pq
    oldseq={r["session"]:r for r in read(R64/"sequences.json.gz")}
    questions={}
    with gzip.open(R65/"navigation/predictions.jsonl.gz","rb") as f:
        for line in f:
            q=json.loads(line)
            questions.setdefault(q["session"],{})[(q["episode"],q["step"])]=q
    cases=read(R65/"search/actor-inputs.json.gz")
    assert sha256((R65/"search/actor-inputs.json.gz").read_bytes()).hexdigest()==read(R65/"search/seal.json")["archives"]["actor-inputs.json.gz"]
    published=[read(R65/"combined"/f) for f in ("development-predictions.json.gz","development-stale.json.gz")]
    bases={r["instance_id"]:r["base_commit"] for r in pq.read_table(PAR,columns=["instance_id","base_commit"]).to_pylist()}
    sessions={sha256(("trace-v1/"+r["trace_key"]).encode()).hexdigest()[:16]:(r["trace_key"],bases[r["instance_id"]])
              for r in csv.DictReader(MAP.read_text("utf-8-sig").splitlines())}
    cat={r["base"]:r for r in read(R65/"navigation/catalogs.json.gz")["catalogs"]}
    bank={};spare={};oracle={};n_raw=0;used=0;source_hashes={}
    for sid,questions_sid in sorted(questions.items()):
        trace,sha=sessions[sid]
        raw=(DATA/"traces"/(trace+".jsonl")).read_bytes()
        assert sha256(raw).hexdigest()==oldseq[sid]["sha256"]
        source_hashes[sid]=oldseq[sid]["sha256"]
        episodes,_=module.episodes_and_search(raw)
        lookup={}
        assert [[lookup.setdefault(p,len(lookup)) for _,p,_ in r] for r,_ in episodes]==oldseq[sid]["episodes"]
        blob=(CACHE/(sha+".paths.gz")).read_bytes()
        assert sha256(blob).hexdigest()==cat[sha]["representation_sha256"]
        catalog=json.loads(gzip.decompress(blob));pathset=set(catalog)
        def anon(p):
            return sha256((sid+"/"+p).encode()).hexdigest()[:20]
        for (eid,t),q in sorted(questions_sid.items()):
            reads,searches=episodes[eid]
            source,anchor,observed=reads[t]
            cutoff=reads[t+1][0]
            key=sid+"/"+str(eid)
            query=key+"/"+str(t)
            old=cases[query]
            assert anon(anchor)==old["current"] and q["repo"]==old["repo"]
            past=[(end,tool,ps) for end,tool,ps in searches if reads[0][2]<end<cutoff]
            assert [dict(tool=tool,paths=[anon(p) for p in ps],fresh=end>observed) for end,tool,ps in past[-3:]]==old["events"]
            recent=[(end,ps) for end,_,ps in past if end>observed]
            history=[(end,ps) for end,_,ps in past]
            assert recent[-3:]==[(end,ps) for end,_,ps in past[-3:] if end>observed]
            prev=list(dict.fromkeys(x for _,x,_ in reversed(reads[:t+1]) if x!=anchor))
            assert [anon(x) for x in prev]==old["recency"]
            assert len(q["seen"])==len(prev)
            extra={i:p for i,p in zip(q["seen"],prev,strict=True) if i>=len(catalog)}
            def name(i):
                return catalog[i] if i<len(catalog) else extra[i]
            assert [name(i) for i in q["seen"]]==prev
            seen=set(q["seen"])
            base=tuple(name(i) for i in q["seen"]+[i for i in q["path"] if i not in seen])
            rank={v:i for i,v in enumerate(base,1)}
            assert len(rank)==len(base)
            keep=min(len(base),max(1,len(seen)))
            imports=sorted({rank[name(i)] for i in q["edges"] if rank.get(name(i),0)>keep})[:2]
            imp_names=[base[i-1] for i in imports]
            banks=[];extras=[];refs=[]
            def encode(items):
                return [[j,len(paths),[rank[p] for p in paths if p in pathset and rank.get(p,0)>keep]] for j,paths in items]
            for w,prefix in enumerate((recent,history)):
                lab=published[w][query]
                assert (len(base),keep,imports)==(lab["pool"],lab["keep"],lab["imports"])
                active=prefix[-3:]
                assert all(x<cutoff for x,_ in prefix)
                banks.append(encode(active));extras.append(encode(prefix[-6:-3]))
                options=[]
                for mask in range(1<<len(active)):
                    removed={x[0] for j,x in enumerate(active) if mask>>j&1}
                    options.append([name_oracle(prefix,removed,b,base,rank,pathset,keep,imp_names) for b in (False,True)])
                assert options[0][0][0]==options[0][1][0]==lab["search"]
                refs.append(options)
            bank.setdefault(key,[]).append([t,source,len(base),keep,imports,*banks])
            spare.setdefault(key,[]).append([t,*extras])
            oracle.setdefault(key,[]).append([t,*refs])
        n_raw+=len(raw);used+=len(questions_sid)
    assert used==len(cases)==len(published[0])==len(published[1])==528
    return bank,spare,oracle,dict(states=used,sessions=len(questions),episodes=len(bank),archive_files_indexed=len(sessions),
        raw_bytes_authenticated=n_raw,source_hashes=source_hashes,
        actor_input_sha256=sha256((R65/"search/actor-inputs.json.gz").read_bytes()).hexdigest(),
        forecast_digests=[sha256((R65/"combined"/f).read_bytes()).hexdigest() for f in ("development-predictions.json.gz","development-stale.json.gz")])


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    bank,spare,oracle,seal=build()
    for name,obj in (("bank.json.gz",bank),("spare.json.gz",spare),("oracle.json.gz",oracle)):
        seal[name]=store(HERE/name,obj,args.verify)
    store(HERE/"seal.json",seal,args.verify)
    print(seal["states"],"transitions",seal["sessions"],"sessions",seal["episodes"],"episodes",seal["bank.json.gz"],flush=True)
