"""Sensitivity to retaining old search results; identical candidate budget and full pool."""
import argparse

from grade import HERE, after, effect, join, read, save
from policy import variants


def compare(tag):
    rows=[]
    stale=read(HERE/(tag+"-stale.json.gz"))
    for q,r,original,_,novel,unit in join(tag):
        f=stale[q]
        assert all(r[k]==f[k] for k in ("pool","keep","imports","fake"))
        orders=variants(f)
        ranks={k:after(original,f["keep"],orders[b]) for k,b in
               (("stale","combined"),("stale_search","search"))}
        ranks["combined"]=after(original,r["keep"],variants(r)["combined"])
        rows.append(dict(q=q,repo=r["repo"],unit=unit,novel=novel,ranks=ranks))
    summary={}
    for name in ("stale","stale_search","combined"):
        xs=[r["ranks"][name] for r in rows]
        summary[name]={f"hit{k}":sum(0<x<=k for x in xs) for k in (1,3,5)}
    return rows,{"n":len(rows),"sums":summary,
                 "fresh_vs":{name:effect(rows,name,"repo") for name in ("stale","stale_search")}}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    for tag in ("development","external"):
        rows,result=compare(tag)
        for f,v in ((tag+"-retention-trials.json.gz",rows),(tag+"-retention.json",result)):
            path=HERE/f
            if args.verify:
                assert read(path)==v
            else:
                save(path,v)
        print(tag,result)
