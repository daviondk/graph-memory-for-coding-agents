"""Independent check of every decision against input paths and every score against the author functions."""
import argparse
import ast
from collections import Counter
import hashlib
from pathlib import PurePosixPath
import re
from statistics import mean
from grade import HERE, EXP, R64, CODE, OKO, CODECACHE, METHODS, RELEASES, original, read, save

def stem(path):
    name=path.rsplit("/",1)[-1]
    title=name.rsplit(".",1)[0] if "." in name else name
    words=re.findall(r"[a-z0-9]+",re.sub(r"(?<=[a-z0-9])(?=[A-Z])"," ",title).lower())
    return set(words).difference("test tests spec specs src lib main __init__ init".split())

def reconstruct(r, prefix, matched):
    carrier=r["orders"]["carrier"]
    paths=prefix["paths"];anchors=set(prefix["anchors"])
    mobile=[i for i in carrier if paths[i] not in anchors]
    channels={i:(any(i in members for events in prefix["events"] for _,_,members in events),
                 any(stem(paths[i])&stem(a) for a in anchors)) for i in mobile}
    valid=mobile[1:]
    inside=[i for i in valid if carrier.index(i)<5]
    outside=[i for i in valid if carrier.index(i)>=5]
    old=inside[-1] if inside else None
    explicit=[i for i in outside if i in matched]
    guarded=[i for i in explicit if any(channels[i]) and old is not None and not any(channels[old])]
    assert [old,explicit,guarded]==[r["incumbent"],r["challengers"],r["admitted"]]
    signatures={str(i):2*int(h)+int(p) for i,(h,p) in channels.items()}
    assert signatures==r["signature"]
    sham=None
    if guarded:
        c=guarded[0]
        ranked=sorted((abs(carrier.index(i)-carrier.index(c)),carrier.index(i),i) for i in outside
                      if i not in matched and channels[i]==channels[c]
                      and PurePosixPath(paths[i]).suffix==PurePosixPath(paths[c]).suffix)
        if ranked:
            sham=ranked[0][2]
    assert sham==r["substitute"]
    for name,pick in (("boundary",explicit[:1]),("guard",guarded[:1]),("matched_guard",guarded[:1] if sham is not None else []),
                      ("placebo",[sham] if sham is not None else [])):
        mapping={old:pick[0],pick[0]:old} if pick and old is not None else {}
        assert [mapping.get(i,i) for i in carrier]==r["orders"][name]
    return len(valid)

def main(verify):
    source=(CODECACHE/"baseline.py").read_bytes()
    expected="5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1"
    assert hashlib.sha256(source).hexdigest()==expected
    funcs=[n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name in ("reciprocal_rank","recall_at")]
    scope={}
    exec(compile(ast.Module(funcs,type_ignores=[]),"official","exec"),scope)
    ranks=read(HERE/"ranks.json.gz");details=read(HERE/"per-query.json.gz")
    truth=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    inputs=read(HERE/"oko-inputs.json.gz")
    inputs.update({t:read(R64/(t+"-inputs.json.gz")) for t in ("base4","base06")})
    old_oko=read(OKO/"ranks.json.gz")
    checks=met=official=0
    stats={}
    for tag in RELEASES:
        code=tag.startswith("base")
        old=read(CODE/(tag+"-ranks.json.gz")) if code else old_oko[int(tag[-1])-1]
        published=read(R64/(tag+"-truth.json.gz")) if code else {}
        oracle_reasons=Counter()
        for row in original(tag):
            q=row["sample_id"]; full=row["ranked_files"];gold=set(truth[q]["gold_files"])
            if not code:
                assert set(row["gold_files"])==gold
            r=ranks[tag][q];d=details[tag][q]
            assert full[:20]==inputs[tag][q]["paths"]
            reconstruct(r,inputs[tag][q],set(old[q]["matched"]))
            checks+=1
            base=r["orders"]["carrier"]
            if r["incumbent"] is not None:
                protected_gold={i for i,p in enumerate(full[:20]) if p in gold}
                current=len(protected_gold.intersection(base[:5]))
                oracles={}
                for kind,n in (("oracle","challengers"),("guard_oracle","admitted")):
                    offers=[set(base[:5])-{r["incumbent"]}|{p} for p in r[n]]
                    largest=max([current]+[len(option&protected_gold) for option in offers])
                    assert largest/len(gold)==d["diagnostics"][kind] or abs(largest/len(gold)-d["diagnostics"][kind])<1e-12
                    oracles[kind]=largest
                if oracles["oracle"]>oracles["guard_oracle"]:
                    oracle_reasons[r["status"]]+=1
            for m,ix in r["orders"].items():
                ranking=[full[i] for i in ix]+full[20:]
                independently={**{"Recall@"+str(k):scope["recall_at"](gold,ranking,k) for k in (5,10,20)},
                               "Hit@5":int(bool(gold.intersection(ranking[:5]))),"MRR":scope["reciprocal_rank"](gold,ranking)}
                assert independently==d["scores"][m]
                met+=len(independently)
                if m=="native":
                    pub=published[q]["official"] if code else row["metrics"]
                    for k,v in independently.items():
                        if k in pub:
                            assert abs(pub[k]-v)<=1e-6
                            official+=1
        stats[tag]=dict(n=len(ranks[tag]),lost_oracle_by_status=dict(oracle_reasons))
    out=dict(actor_decisions_reconstructed=checks,score_cells_verified=met,published_native_fields_checked=official,
             official_scorer_sha256=expected,systems=stats)
    save("audit.json",out,verify)
    print(out)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
