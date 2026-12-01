"""Validate delayed rewards, all ranks and metrics via direct prefixes and exact fractions."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

BASE=Path(__file__).resolve().parent


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def rational_rank(first,second,hot):
    output=[]
    weight_scores={f:ip for ip,f in enumerate(first,1)}
    alt_scores={f:ip for ip,f in enumerate(second,1)}
    for ix in range(5):
        ranks={}
        for f in set(first).union(second):
            left=Fraction(ix,8+weight_scores[f]) if f in weight_scores else 0
            right=Fraction(4-ix,8+alt_scores[f]) if f in alt_scores else 0
            ranks[f]=left+right
        output.append(sorted(ranks,key=lambda f:(ranks[f],hot[f],-f),reverse=True)[:8])
    return output


def best(rewards,personal):
    order=(2,1,3,0,4)
    if not rewards:
        return (2,2)
    repo=[sum(label[w] for _,label in rewards[-32:])/len(rewards[-32:]) for w in range(5)]
    anchor=[sum(label[w] for _,label in personal[-8:]) for w in range(5)]
    return max(order,key=lambda w:repo[w]),max(order,key=lambda w:8*repo[w]+anchor[w])


def audit_project(stream,case,mode):
    ids={}
    committed=[]
    checked=measured=0
    rewards=[]
    rows=iter(case["rows"])
    count=0
    split=sum(2<=len(n)<=64 for _,n in stream)//2
    for step,(sha,paths) in enumerate(stream):
        names=[] if len(paths)>64 else paths
        if step>=64 and len(names)>=2:
            raw=sha if mode=="B" else sha256(b"rank62-alt:"+sha.encode()).hexdigest()
            candidate=names[int(raw,16)%len(names)]
            anchor=ids.get(candidate,-1)
            priority=Counter(f for change in committed[-32:] for f in change)
            incident=[h for h in committed if anchor in h]
            pool=set(ids.values())-{anchor}
            parents=[]
            for history in (incident,incident[-8:]):
                acc=Counter(f for h in history for f in h)
                parents.append(sorted(pool,key=lambda f:(acc[f],priority[f],-f),reverse=True)[:16])
            assert len(parents)==2
            orders=rational_rank(*parents,priority)
            personal=[r for r in rewards if r[0]==candidate]
            g,w=best(rewards,personal)
            row=next(rows)
            assert (step,count,sha,candidate,anchor,len(pool))==tuple(row[k] for k in ("step","prefix","sha","anchor","anchor_id","pool"))
            assert row["prior_labels"]==[min(32,len(rewards)),min(8,len(personal))]
            assert row["measured"]==(count>=split)
            assert orders==row["orders"] and parents==row["parents"] and (g,w)==(row["global_choice"],row["choice"])
            gold=set(names)-{candidate}
            seen={ids[p] for p in gold if p in ids}
            assert gold==set(row["targets"]) and seen==set(row["visible"])
            values=[Fraction(len(seen.intersection(top)),len(gold)) for top in orders]
            for i,top in enumerate(orders):
                targets=set(top).intersection(seen)
                reciprocal=max((1/(top.index(f)+1) for f in targets),default=0)
                assert [float(values[i]),bool(targets),reciprocal]==row["metrics"][i]
            rewards.append((candidate,values))
            checked+=1
            measured+=int(row["measured"])
        committed.append([ids.setdefault(f,len(ids)) for f in names])
        count+=int(len(names)>=2)
    assert next(rows,None) is None and list(ids)==case["paths"]
    return checked,measured


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    tag="fresh" if args.fresh else "development"
    data=read(BASE/f"{tag}-rows.json.gz")
    stats=read(BASE/f"{tag}-results.json")
    total=Counter()
    for panel,digest in data["sources"].items():
        fp=BASE.parent/panel/"events.json.gz"
        assert sha256(fp.read_bytes()).hexdigest()==digest
        for repo,stream in read(fp).items():
            for mode in ("B","alt"):
                case=data["cases"][mode][repo]
                checked,measured=audit_project(stream,case,mode)
                total.update(model_streams=1,delayed_feedback_steps=checked,scored_queries=measured,
                             fixed_grid_rank_lists=5*checked,adaptive_choices=checked)
                populated=[r for r in case["rows"] if r["measured"]]
                if not populated:
                    assert stats[mode][panel]["projects"][repo] is None
                    continue
                methods=stats[mode][panel]["projects"][repo]["metrics"]
                for m,w in (("anchor8",0),("blend25",1),("blend50",2),("blend75",3),("graph",4),
                            ("global","global_choice"),("adaptive","choice")):
                    for i,k in enumerate(("recall","hit","rr")):
                        val=mean(r["metrics"][w if isinstance(w,int) else r[w]][i] for r in populated)
                        assert abs(val-methods[m][k])<1e-14
    path=BASE/f"{tag}-audit.json"
    if args.verify:
        assert read(path)==dict(total)
    else:
        path.write_text(json.dumps(total,indent=2)+"\n",encoding="utf-8")
    print(tag,dict(total))


if __name__=="__main__":
    main()
