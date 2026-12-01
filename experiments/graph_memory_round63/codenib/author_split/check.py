"""Cross-check CodeNib split membership, native scores and precomputed paired outcomes."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from math import ceil, floor, isclose
from pathlib import Path
import random
from statistics import mean

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
RECEIPT_SHA = "fcea25b52aa465da724c70d0f9e3880fe40e02408c57d393ae60f04e1ffa67d9"
DEFAULT = Path("D:/CodexResearch/x20-r63-codenib-input/arb_full.json")
MEASURES = ("Recall@5","BCY@8000")
POLICIES = ("native","path","path_history")


def local(name):
    return json.loads(gzip.decompress((PARENT/name).read_bytes()))


def interval(sample):
    seq = sorted(sample)
    result = []
    for p in (0.025,0.975):
        x = p*(len(seq)-1)
        result.append(seq[floor(x)]+(x-floor(x))*(seq[ceil(x)]-seq[floor(x)]))
    return result


def group(ids, outcomes, inputs, ranks, receipt, split):
    projects = sorted({inputs[q]["repo"] for q in ids})
    groups = [[q for q in ids if inputs[q]["repo"]==p] for p in projects]
    rng = random.Random(63068)
    draws = [rng.choices(range(len(projects)),k=len(projects)) for _ in range(10_000)]
    denominators = [sum(len(groups[i]) for i in draw) for draw in draws]
    expected = receipt["methods"]["rerank_4b"]["by_split"][split]
    baseline = {k:mean(outcomes[q]["native"][k] for q in ids) for k in expected}
    assert all(abs(v-expected[k])<=0.00000051 for k,v in baseline.items())
    published_four = {"dev":("0.8057","0.3507"),"heldout":("0.7960","0.3099")}
    assert tuple(format(baseline[k],".4f") for k in ("Recall@20","MRR")) == published_four[split]
    stats = {p:{k:mean(outcomes[q][p][k] for q in ids) for k in (*MEASURES,"Recall@20","MRR")}
             for p in POLICIES}
    pairs = {}
    for a,b in (("path_history","path"),("path_history","native"),("path","native")):
        d = {}
        for k in MEASURES:
            diff = {q:outcomes[q][a][k]-outcomes[q][b][k] for q in ids}
            sums = [sum(diff[q] for q in block) for block in groups]
            boot = [sum(sums[i] for i in draw)/n for draw,n in zip(draws,denominators,strict=True)]
            d[k]=dict(delta=mean(diff.values()),ci=interval(boot),win=sum(x>0 for x in diff.values()),
                      loss=sum(x<0 for x in diff.values()),tie=sum(x==0 for x in diff.values()))
        pairs[a+"-"+b]=dict(metrics=d,changed_top5=sum(set(ranks[q][a][:5])!=set(ranks[q][b][:5]) for q in ids))
    return dict(n=len(ids),repositories=len(projects),types=dict(Counter(inputs[q]["kind"] for q in ids)),
                id_sha256=sha256(("\n".join(sorted(ids))+"\n").encode()).hexdigest(),
                verified_author_baseline=baseline,metrics=stats,paired=pairs)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt",type=Path,default=DEFAULT)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    raw=args.receipt.read_bytes()
    assert sha256(raw).hexdigest()==RECEIPT_SHA
    receipt=json.loads(raw)
    inputs=local("inputs.json.gz"); ranks=local("ranks.json.gz"); grades=local("per-query.json.gz")
    published_main=local("results.json.gz")["summaries"]
    assignment={q:("dev" if sha256(q.encode("utf-8")).digest()[0]%2==0 else "heldout") for q in grades}
    assert assignment==dict(zip(receipt["case_order"],receipt["split"],strict=True))
    assert ranks.keys()==inputs.keys()==assignment.keys()
    assert Counter(assignment.values())==dict(dev=164,heldout=181)
    for i,q in enumerate(receipt["case_order"]):
        for j,k in enumerate(receipt["metric_order"]):
            assert abs(grades[q]["native"][k]-receipt["cases"]["rerank_4b"]["metrics"][i][j])<=0.00000051
    output={}
    for split in ("dev","heldout"):
        ids=sorted(q for q in assignment if assignment[q]==split)
        out=group(ids,grades,inputs,ranks,receipt,split)
        for policy,stats in out["metrics"].items():
            for k,value in stats.items():
                assert isclose(value,published_main[split]["metrics"][policy][k],abs_tol=1e-12)
        output[split]=out
    hashes={n:sha256((PARENT/n).read_bytes()).hexdigest() for n in
            ("inputs.json.gz","ranks.json.gz","per-query.json.gz")}
    seal=json.loads((PARENT/"seal.json").read_bytes())
    assert hashes["ranks.json.gz"]==seal["ranks"]
    result=dict(receipt_sha256=RECEIPT_SHA,input_hashes=hashes,split_definition="even first SHA256 byte of UTF-8 sample_id = dev",
                receipt_cells_checked=345*len(receipt["metric_order"]), bootstrap_repetitions=10000,
                bootstrap_seed=63068,estimand="query mean; sample repository clusters within each author split",splits=output)
    encoded=(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
    file=HERE/"results.json"
    if args.verify:
        assert file.read_bytes()==encoded
    else:
        file.write_bytes(encoded)
    for split,r in output.items():
        print(split,r["n"],r["repositories"],r["metrics"],r["paired"])


if __name__=="__main__":
    main()
