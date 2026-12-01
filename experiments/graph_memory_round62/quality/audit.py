"""Independent brute-force audit from the Git prefix; no imports from the scorer."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

HERE=Path(__file__).resolve().parent


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def check_repo(stream, logged, physical):
    history=[]
    ids={}
    digest=sha256()
    remaining=iter(logged["rows"])
    halfway=sum(1 for _,ls in stream if len(ls) in range(2,65))//2
    checks=preds=0
    prefix=0
    for t,(rev,names) in enumerate(stream):
        eligible=names if len(names)<=64 else []
        if t>=64 and len(eligible)>1 and prefix>=halfway:
            row=next(remaining)
            anchor_name=eligible[int(rev,16)%len(eligible)]
            anchor=ids.get(anchor_name,-1)
            assert (row["sha"],row["anchor"],row["step"],row["prefix"],row["anchor_id"])==(rev,anchor_name,t,prefix,anchor)
            gold=set(eligible)-{anchor_name}
            visible={ids[p] for p in gold if p in ids}
            pool=set(ids.values())-{anchor}
            assert sorted(gold)==sorted(row["targets"]) and set(row["visible"])==visible
            assert row["ncols"]==len(ids) and row["pool"]==len(pool)
            assert row["ceiling"]==min(8,len(visible))/len(gold)
            hits_of_anchor=[h for h in history if anchor in h]
            short=Counter(f for h in history[-32:] for f in h)
            ref={"freq32":short,
                 "freq_all":Counter(f for h in history for f in h),
                 "last_touch":{f:i for i,h in enumerate(history) for f in h},
                 "anchor8":Counter(f for h in hits_of_anchor[-8:] for f in h),
                 "graph":Counter(f for h in hits_of_anchor for f in h)}
            for method,scores in ref.items():
                answer=sorted(pool,key=lambda f:(scores.get(f,0),short[f],-f),reverse=True)[:8]
                expected=[[f,scores.get(f,0)] for f in answer]
                assert expected==row["ranks"][method]
                relevant=set(answer)&visible
                rr=max((1/(answer.index(f)+1) for f in relevant),default=0)
                assert [len(relevant)/len(gold),bool(relevant),rr]==row["metrics"][method]
                if method=="graph":
                    digest.update(json.dumps(expected,separators=(",",":")).encode()+b"\n")
                preds+=1
            checks+=1
        history.append({ids.setdefault(p,len(ids)) for p in eligible})
        prefix+=int(len(eligible)>1)
    assert next(remaining,None) is None and logged["paths"]==list(ids)
    assert logged["rank_sha"]==digest.hexdigest()
    for arm in physical:
        assert arm["rank_sha"]==digest.hexdigest()
        assert [(r[0],r[1]) for r in arm["rows"]]==[(r["prefix"],r["anchor_id"]) for r in logged["rows"]]
    return checks,preds


def aggregate(rows, methods):
    for method, indicators in methods.items():
        for i,k in enumerate(("recall","hit","rr")):
            assert abs(mean(r["metrics"][method][i] for r in rows)-indicators[k])<1e-14


def main():
    data=read(HERE/"predictions.json.gz")
    stats=read(HERE/"results.json")
    groups=[]
    n=p=jobs=ranks=0
    for panel,prefix,ref_id in (("panel","new","new"),("confirmation","confirm","confirmation")):
        source=HERE.parent/panel/"events.json.gz"
        archive=HERE.parent/"point_refill"/f"{prefix}-frames.json.gz"
        assert data["sources"][panel]=={"events":sha256(source.read_bytes()).hexdigest(),"frames":sha256(archive.read_bytes()).hexdigest()}
        frames=read(archive)["cases"]
        batch=[]
        for repo,stream in read(source).items():
            logged=data["repositories"][repo]
            physical=[frames[f"{ref_id}/1024/12/{m}/{repo}"] for m in ("frontier","threats")]
            windows,predictions=check_repo(stream,logged,physical)
            n+=windows
            p+=predictions
            jobs+=1
            ranks+=len(physical)
            batch.extend(logged["rows"])
            aggregate(logged["rows"],stats[panel]["projects"][repo]["methods"])
        aggregate(batch,stats[panel]["pooled"]["methods"])
        groups.extend(batch)
    aggregate(groups,stats["all"]["pooled"]["methods"])
    result=dict(repositories=jobs,matched_queries=n,ranked_predictions=p,matched_physical_rank_digests=ranks,
                exact_physical_query_anchors_across_two_arms=2*n, unseen_targets=sum(len(r["targets"])-len(r["visible"]) for r in groups))
    print(result)
    return result


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    result=main()
    if args.verify:
        assert read(HERE/"audit.json")==result
    else:
        (HERE/"audit.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
