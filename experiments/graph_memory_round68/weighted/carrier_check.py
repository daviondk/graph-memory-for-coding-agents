"""Additional descriptive paired analysis of the inherited weighted carrier on the same releases."""
import argparse
from collections import defaultdict
import random
from statistics import mean
from forecast import HERE
from rank import read,write

def effect(rows,base,metric):
    gr=defaultdict(list)
    for repo,scores in rows:
        gr[repo].append(scores["path_history"][metric]-scores[base][metric])
    groups=[gr[g] for g in sorted(gr)]
    ss=list(map(sum,groups));ns=list(map(len,groups));n=len(gr)
    rng=random.Random(680415);bs=[]
    for _ in range(10000):
        ix=rng.choices(range(n),k=n)
        bs.append(sum(ss[i] for i in ix)/sum(ns[i] for i in ix))
    bs.sort();ds=[d for g in groups for d in g];eps=1e-12
    return dict(delta=mean(ds),repo_ci95=[bs[249],bs[9749]],equal_repo=mean(map(mean,groups)),
                wins=sum(d>eps for d in ds),losses=sum(d< -eps for d in ds),ties=sum(abs(d)<=eps for d in ds))

def main(verify):
    raw=read(HERE/"per-query.json.gz");out={}
    for tag in (*sorted(raw),"oko_mean"):
        tags=["oko1","oko2","oko3"] if tag=="oko_mean" else [tag]
        rows=[]
        for q in sorted(raw[tags[0]]):
            rs=[raw[t][q] for t in tags]
            scores={m:{k:mean(r["scores"]["full"][m][k] for r in rs) for k in rs[0]["scores"]["full"][m]} for m in rs[0]["scores"]["full"]}
            rows.append((rs[0]["repo"],scores))
        means={m:{k:mean(s[m][k] for _,s in rows) for k in rows[0][1][m]} for m in rows[0][1]}
        out[tag]=dict(means=means,contrasts={b:{k:effect(rows,b,k) for k in ("Recall@5","Recall@10","MRR")} for b in ("native","history","path")})
    p=HERE/"carrier-comparison.json"
    if verify:
        assert out==read(p)
    else:
        write(p,out)
    print(out["oko_mean"]["contrasts"]["native"]["Recall@5"],out["oko_mean"]["means"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
