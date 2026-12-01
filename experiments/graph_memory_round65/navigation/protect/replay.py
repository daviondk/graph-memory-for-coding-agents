"""Re-evaluate preregistered insertions after protecting the complete seen-file prefix."""
import gzip
import json
import random
import sys
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
PARENT=HERE.parent
sys.path.insert(0,str(PARENT))
from catalog import digest, packed
from ranking import orders
from evaluate import identity, measures, METRICS, SEED, position

METHODS=("recency_path","one_protected","all_protected","protected_placebo")


def insert_after(base, picks, s):
    if not picks:
        return list(base)
    assert not set(picks)&set(base[:s])
    return list(base[:s])+list(picks)+[p for p in base[s:] if p not in picks]


def ordered(q):
    base=orders(q)[2]
    m=len(q["seen"])
    assert base[:m]==q["seen"] and len(set(q["seen"]))==m
    eligible=set(q["edges"])-set(q["seen"])-set(base[:1])
    real=[p for p in base if p in eligible][:2]
    fake=q["placebo"]
    s=min(len(base),max(1,m))
    single=insert_after(base,real,min(len(base),1))
    protected=insert_after(base,real,s)
    placebo=insert_after(base,fake,s)
    assert protected[:m]==placebo[:m]==base[:m]
    assert set(base)==set(protected)==set(placebo) and len(base)==len(protected)==len(placebo)
    return (base,single,protected,placebo),real,fake,s


def aggregate(rows,repos):
    ns=Counter(r["repo"] for r in rows)
    sums={repo:{k:[0.,0.,0.,0.] for k in METHODS} for repo in repos}
    for r in rows:
        for i,k in enumerate(METHODS):
            for j,v in enumerate(measures(r["ranks"][i])):
                sums[r["repo"]][k][j]+=v
    n=len(rows)
    out={"n":n,"means":{m:{k:sum(s[m][i] for s in sums.values())/n for i,k in enumerate(METRICS)} for m in METHODS},
         "by_repo":{repo:{"n":ns[repo],"totals":{m:dict(zip(METRICS,vals)) for m,vals in d.items()}} for repo,d in sums.items()}}
    gen=random.Random(SEED)
    draws=[]
    for _ in range(10000):
        weights=Counter(gen.choices(repos,k=len(repos)))
        sz=sum(ns[r]*w for r,w in weights.items())
        if sz:
            draws.append((weights,sz))
    effects={}
    for b in ("recency_path","one_protected","protected_placebo"):
        bv=METHODS.index(b)
        for j,k in enumerate(METRICS):
            ds={r:sums[r]["all_protected"][j]-sums[r][b][j] for r in repos}
            boots=sorted(sum(ds[r]*w for r,w in weights.items())/count for weights,count in draws)
            def percentile(p):
                x=p*(len(boots)-1)
                i=int(x)
                return boots[i]+(x-i)*(boots[min(i+1,len(boots)-1)]-boots[i])
            outcomes=[(measures(r["ranks"][2])[j],measures(r["ranks"][bv])[j]) for r in rows]
            effects.setdefault(b,{})[k]=dict(delta=sum(ds.values())/n,ci95=[percentile(.025),percentile(.975)],
                                              wins=sum(x>y for x,y in outcomes),losses=sum(x<y for x,y in outcomes))
    out["all_protected_minus"]=effects
    return out


def main():
    seal=json.loads((PARENT/"prediction_seal.json").read_bytes())
    p=PARENT/"predictions.jsonl.gz"
    assert digest(p.read_bytes())==seal["predictions_file_sha256"]
    labels={identity(r):r for r in json.load(gzip.open(PARENT/"labels.json.gz","rt"))}
    prior={identity(r):r["ranks"] for r in json.load(gzip.open(PARENT/"ranks.json.gz","rt"))}
    rows=[]
    for line in gzip.open(p,"rb"):
        q=json.loads(line)
        gold=labels[identity(q)]
        tgt=gold["next_read"]
        ls,real,fake,cut=ordered(q)
        ranks=[position(order,tgt) for order in ls]
        earlier=prior[identity(q)]
        assert ranks[0:2]==earlier[2:4]
        if not gold["novel"]:
            assert ranks[2]==ranks[3]==ranks[0]
        rows.append(dict(session=q["session"],repo=q["repo"],episode=q["episode"],step=q["step"],novel=gold["novel"],ranks=ranks,
                         protected=cut,visited=len(q["seen"]),real=len(real),placebo=len(fake),top3changed=ls[2][:3]!=ls[0][:3]))
    assert len(rows)==len(labels)==len(prior)==528
    repos=sorted(set(r["repo"] for r in rows))
    result=dict(methods=METHODS,seed=SEED,bootstrap=10000,checked_all_visited_positions=sum(r["visited"] for r in rows),
                scopes={scope:aggregate(selected,repos) for scope,selected in
                        (("all",rows),("novel",[r for r in rows if r["novel"]]),("repeat",[r for r in rows if not r["novel"]]))})
    (HERE/"ranks.json.gz").write_bytes(packed(rows))
    (HERE/"results.json").write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf8")
    print("Validated",len(rows),"prefixes,", result["checked_all_visited_positions"],"seen-file positions")
    if result["scopes"]["all"]["all_protected_minus"]["recency_path"]["hit3"]["delta"] <= 0:
        return
    sorted_rows=sorted(rows,key=identity)
    wins=[r for r in sorted_rows if 0<r["ranks"][2]<=3 and not 0<r["ranks"][0]<=3]
    losses=[r for r in sorted_rows if 0<r["ranks"][0]<=3 and not 0<r["ranks"][2]<=3]
    chosen=[("gain-1",wins[0])]
    second=next((r for r in wins if r["repo"]!=wins[0]["repo"]),None)
    if second:
        chosen.append(("gain-2",second))
    if losses:
        chosen.append(("loss",losses[0]))
    else:
        chosen.append(("unchanged",next(r for r in sorted_rows if r["real"] and r["ranks"][2]==r["ranks"][0])))
    # Post-outcome teaching example, outside the three registered illustrations:
    # show an actual repeated file displaced only by the one-slot policy.
    retained=next((r for r in sorted_rows if not r["novel"] and 0<r["ranks"][2]<=3 and not 0<r["ranks"][1]<=3),None)
    if retained:
        chosen.append(("protected-repeat",retained))
    cases={}
    keyed={identity(r):name for name,r in chosen}
    for line in gzip.open(p,"rb"):
        q=json.loads(line)
        key=identity(q)
        if key not in keyed:
            continue
        ls,real,fake,s=ordered(q)
        cases[keyed[key]]=dict(query=key,repo=q["repo"],base=ls[0],visited=q["seen"],real=real,placebo=fake,target=labels[key]["next_read"],
                               novel=labels[key]["novel"],catalog_size=q["catalog_size"],
                               expected=[position(order,labels[key]["next_read"]) for order in ls])
    (HERE/"cases.json.gz").write_bytes(packed(cases))


if __name__=="__main__":
    main()
