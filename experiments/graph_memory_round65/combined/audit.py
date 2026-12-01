"""Independent list replay from full frozen orders, compared to offset arithmetic for every target."""
import argparse
import gzip
import json
from itertools import permutations
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent


def load(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def rankings(rec):
    a=rec["imports"]
    b=rec["search"]
    p=rec["fake"]
    return dict(base=[],imports=a,search=b,combined=list(dict.fromkeys(b+a))[:2],
                import_first=list(dict.fromkeys(a+b))[:2],placebo=list(dict.fromkeys(b+p))[:2])


def audit(tag):
    rep=ROUND/"navigation"
    if tag=="external":
        rep=rep/"replication"
    labels=load(rep/"labels.json.gz")
    loc=lambda r:(r["issue"],r["actor"],r["source_step"]) if tag=="external" else (r["session"],r["episode"],r["step"])
    truth={loc(r):r for r in labels}
    pred=load(HERE/(tag+"-predictions.json.gz"))
    observed={r["q"]:r for r in load(HERE/(tag+"-grades.json.gz"))}
    checked=protected=union_miss=joint_only=0
    with gzip.open(rep/"predictions.jsonl.gz","rt",encoding="utf-8") as file:
        for line in file:
            item=json.loads(line)
            y=truth[loc(item)]
            if tag=="external":
                q=f"{item['issue']}/{item['actor']}/{y['target_step']}"
                target=y["target"]
            else:
                q=f"{item['session']}/{item['episode']}/{item['step']}"
                target=y["next_read"]
            rec=pred[q]
            seen=item["seen"]
            touched=set(seen)
            order=seen+[x for x in item["path"] if x not in touched]
            k=min(len(order),max(1,len(seen)))
            assert k==rec["keep"] and len(order)==rec["pool"]
            for method,indices in rankings(rec).items():
                picked=[order[i-1] for i in indices]
                assert len(picked)<=2 and all(i>k for i in indices)
                tail=[x for x in order[k:] if x not in picked]
                ranked=order[:k]+picked+tail
                rank=ranked.index(target)+1 if target in ranked else 0
                assert len(ranked)==len(order) and ranked[:len(seen)]==seen
                assert observed[q]["ranks"][method]==rank
                checked+=1
                protected+=len(seen)
            def hit(a):
                return 0<observed[q]["ranks"][a]<=3
            individual=hit("imports") or hit("search")
            union_miss+=individual and not hit("combined")
            joint_only+=hit("combined") and not individual
    assert checked==len(observed)*6
    return dict(queries=len(observed),exact_rank_checks=checked,protected_slot_checks=protected,
                missed_individual_union=union_miss,unique_to_combination=joint_only)


def check_budget():
    checks = 0
    base = list(range(5))
    for k in range(1, len(base)+1):
        mobile = base[k:]
        lists = [tuple()] + [(p,) for p in mobile] + list(permutations(mobile, 2))
        def insert(picks):
            return base[:k] + list(picks) + [p for p in mobile if p not in picks]
        for search in lists:
            for imports in lists:
                two = list(dict.fromkeys(search + imports))[:2]
                combined = insert(two)
                first, second = insert(search), insert(imports)
                for depth in range(1, len(base)+1):
                    assert set(combined[:depth]) <= set(first[:depth]) | set(second[:depth])
                    checks += 1
    return checks


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res={t:audit(t) for t in ("development","external")}
    res["small_budget_union_checks"]=check_budget()
    file=HERE/"audit.json"
    if args.verify:
        assert load(file)==res
    else:
        file.write_bytes((json.dumps(res,indent=2,sort_keys=True)+"\n").encode())
    print(res)
