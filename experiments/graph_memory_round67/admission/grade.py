"""Paired evaluation of sealed boundary decisions. No actor, model or network."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import random
from statistics import mean
from pathlib import Path
import gzip
import json
import hashlib

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
CODE=EXP/"graph_memory_round65/codenib"
R64=EXP/"graph_memory_round64/dispatch"
OKO=EXP/"graph_memory_round66/oko"
CODECACHE=Path("D:/CodexResearch/x20-r63-codenib-input")
OKOCACHE=Path("D:/CodexResearch/x20-r55-edit-history")
RELEASES={
    "base4":("rerank_4b_predictions.json.gz","b8adbc296b4840d9fa9970e32856ad23ff836f2a0ade575f20b035f12c4f2881"),
    "base06":("rerank_predictions.json.gz","53cfda2afede0ea8ec87e8586d2b25898fb3edaab639d263af8e0a9983bd5cb7"),
    "oko1":("oko-0.9.1-run1_details.jsonl","c5a7f218fe1c1aead870acef2d8939da1884e0e4d30cec78f23cef41f05420cf"),
    "oko2":("oko-0.9.1-run2_details.jsonl","5f3820832a2801e54a96668d4a349b74fb06a259489c1a0ca6edcc113ce05567"),
    "oko3":("oko-0.9.1-run3_details.jsonl","16a82c99312a34d354fd81a3b68164808e1dd9273579b2554c7c9327311e20e3"),
}
METRICS=("Recall@5","Recall@10","Recall@20","Hit@5","MRR")
METHODS=("native","carrier","naive","boundary","guard","matched_guard","placebo")
PAIRS=(("guard","carrier"),("guard","naive"),("guard","boundary"),("matched_guard","placebo"),("boundary","carrier"),("naive","carrier"))

def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)

def save(n,obj,verify):
    p=HERE/n
    if verify:
        assert read(p)==obj,n
        return
    if p.suffix==".gz":
        packed=json.dumps(obj,sort_keys=True,separators=(",",":")).encode()
        p.write_bytes(gzip.compress(packed,mtime=0))
    else:
        p.write_text(json.dumps(obj,indent=2,sort_keys=True)+"\n",encoding="utf-8")

def original(tag):
    name,checksum=RELEASES[tag]
    p=(OKOCACHE if tag.startswith("oko") else CODECACHE)/name
    data=p.read_bytes()
    assert hashlib.sha256(data).hexdigest()==checksum
    if p.suffix==".gz":
        return json.loads(gzip.decompress(data))
    return list(map(json.loads,data.splitlines()))

def score(files,gold):
    places=[i for i,p in enumerate(files,1) if p in gold]
    return {**{"Recall@"+str(k):sum(i<=k for i in places)/len(gold) for k in (5,10,20)},
            "Hit@5":int(bool(places and places[0]<=5)),"MRR":1/places[0] if places else 0}

def diagnostics(row,gold_idx,gold_size):
    carrier=row["orders"]["carrier"]
    challengers=row["challengers"]
    admitted=row["admitted"]
    victim=row["incumbent"]
    winner=admitted[0] if admitted else None
    plain=challengers[0] if victim is not None and challengers else None
    def role(candidate):
        if candidate is None:
            return "skip"
        return ("both" if victim in gold_idx else "win") if candidate in gold_idx else ("loss" if victim in gold_idx else "neither")
    def gain(options):
        return int(victim is not None and victim not in gold_idx and bool(set(options)&gold_idx))
    base_recall=len(set(carrier[:5])&gold_idx)/gold_size
    weak_gain,strict_gain=gain(challengers),gain(admitted)
    counts=Counter({row["status"]:1,"candidate_files":len(carrier),"below_cutoff_evidence":len(challengers),
                    "has_challenger":int(bool(challengers)),"admitted_pairs":len(admitted),
                    "first5_changed":int(set(carrier[:5])!=set(row["orders"]["guard"][:5])),
                    "below_cutoff_evidence_gold":len(set(challengers)&gold_idx),
                    "has_below_cutoff_gold":int(bool(set(challengers)&gold_idx)),
                    "attainable_rows":weak_gain,"guard_attainable_rows":strict_gain,
                    "oracle_gain_blocked":weak_gain-strict_gain,
                    "boundary_win_lost":int(role(plain)=="win" and role(winner)!="win"),
                    "boundary_loss_avoided":int(role(plain)=="loss" and role(winner)!="loss"),
                    "boundary_loss_created":int(role(plain)!="loss" and role(winner)=="loss"),
                    "boundary_win_created":int(role(plain)!="win" and role(winner)=="win"),
                    "matched":int(row["substitute"] is not None),
                    "guard_"+role(winner):1,"boundary_"+role(plain):1})
    distance=abs(carrier.index(row["substitute"])-carrier.index(winner)) if row["substitute"] is not None else None
    return dict(counts=dict(counts),distance=distance,oracle=base_recall+weak_gain/gold_size,
                guard_oracle=base_recall+strict_gain/gold_size)

@lru_cache(maxsize=1)
def draws(n):
    rng=random.Random(671455)
    return [rng.choices(range(n),k=n) for _ in range(10000)]

def paired(rows,left,right):
    groups=defaultdict(list)
    for row in rows.values():
        groups[row["repo"]].append(row["scores"][left]["Recall@5"]-row["scores"][right]["Recall@5"])
    samples=[groups[n] for n in sorted(groups)]
    sizes=list(map(len,samples)); sums=list(map(sum,samples));means=list(map(mean,samples))
    ds=[v for g in samples for v in g]
    a=[];b=[]
    for draw in draws(len(groups)):
        a.append(sum(sums[i] for i in draw)/sum(sizes[i] for i in draw))
        b.append(sum(means[i] for i in draw)/len(draw))
    def ci(values):
        values.sort()
        return [values[249],values[9749]]
    eps=1e-12
    return dict(query_delta=mean(ds),query_ci=ci(a),repo_delta=mean(means),repo_ci=ci(b),
                wins=sum(v>eps for v in ds),losses=sum(v < -eps for v in ds),ties=sum(abs(v)<=eps for v in ds))

def summarize(rows,diag):
    out=dict(average={m:{v:mean(row["scores"][m][v] for row in rows.values()) for v in METRICS} for m in METHODS},
             contrasts={a+"-"+b:paired(rows,a,b) for a,b in PAIRS})
    if diag:
        counts=Counter(); distances=[]
        for r in rows.values():
            d=r["diagnostics"]
            counts.update(d["counts"])
            if d["distance"] is not None:
                distances.append(d["distance"])
        out.update(counts=dict(counts),oracle=mean(r["diagnostics"]["oracle"] for r in rows.values()),
                   guard_oracle=mean(r["diagnostics"]["guard_oracle"] for r in rows.values()),
                   matched_rank_distance=dict(n=len(distances),mean=mean(distances) if distances else None,
                                              max=max(distances,default=None)))
    return out

def main(verify):
    frozen=read(HERE/"ranks.json.gz")
    canonical=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    old_oko=read(OKO/"per-query.json.gz")
    results={};cases={}
    for tag in RELEASES:
        cod=tag.startswith("base")
        old=read(CODE/(tag+"-graded.json.gz")) if cod else old_oko
        raw_truth=read(R64/(tag+"-truth.json.gz")) if cod else {}
        rows={}
        for record in original(tag):
            q=record["sample_id"]; r=frozen[tag][q]; y=canonical[q]
            assert (record["repo"],record["base_commit"])==(y["repo"],y["base"])
            gold=set(y["gold_files"]);paths=record["ranked_files"]
            assert len(gold)>0 and len(set(paths))==len(paths)
            idx={i for i,p in enumerate(paths[:20]) if p in gold}
            scores={}
            for m,ix in r["orders"].items():
                scores[m]=score([paths[i] for i in ix]+paths[20:],gold)
            checks=raw_truth[q]["official"] if cod else record["metrics"]
            for k in METRICS:
                if k in checks:
                    assert abs(scores["native"][k]-checks[k])<=1e-6
            previous=old[q]["scores"] if cod else old[q]["runs"][int(tag[-1])-1]
            for m,pre in (("native","native"),("carrier","path_history" if cod else "native"),
                          ("naive","path_history_content" if cod else "content")):
                assert all(scores[m][k]==previous[pre][k] for k in METRICS if k in previous[pre])
            assert len({s["Recall@20"] for s in scores.values()})==1
            diag=diagnostics(r,idx,len(gold))
            diff=scores["guard"]["Recall@5"]-scores["carrier"]["Recall@5"]
            c=diag["counts"]
            assert abs(diff-(c.get("guard_win",0)-c.get("guard_loss",0))/len(gold))<1e-12
            assert scores["carrier"]["Recall@5"]-1e-12 <= diag["guard_oracle"] <= diag["oracle"]+1e-12
            rows[q]=dict(repo=y["repo"],scores=scores,diagnostics=diag)
        assert set(rows)==set(canonical) and len(rows)==345
        cases[tag]=rows
        results[tag]=summarize(rows,True)
    triple={}
    for q in canonical:
        rs=[cases[t][q] for t in ("oko1","oko2","oko3")]
        triple[q]=dict(repo=rs[0]["repo"],scores={m:{k:mean(r["scores"][m][k] for r in rs) for k in METRICS} for m in METHODS})
    results["oko_mean"]=summarize(triple,False)
    save("per-query.json.gz",cases,verify)
    save("results.json",results,verify)
    for tag,r in results.items():
        print(tag,{m:round(r["average"][m]["Recall@5"],6) for m in METHODS},r["contrasts"]["guard-carrier"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
