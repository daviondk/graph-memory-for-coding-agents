"""Independent index arithmetic, data-coverage and timing audit without source downloads."""
import gzip
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent


def read(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def index_shift(base,picks,keep,y):
    if y not in base:
        return 0
    k=base.index(y)+1
    if k<=keep:
        return k
    if y in picks:
        return keep+1+picks.index(y)
    return k+sum(base.index(p)+1>k for p in picks)


def main():
    key=lambda r:(r["issue"],r["actor"],r["source_step"])
    labels={key(r):r for r in read("labels.json.gz")}
    labeled={key(r):r for r in read("ranks.json.gz")}
    seen_queries=set()
    for line in gzip.open(HERE/"predictions.jsonl.gz","rb"):
        q=json.loads(line); prefix=key(q)
        assert prefix not in seen_queries and "target" not in q and "target_step" not in q
        seen_queries.add(prefix)
        g=labels[prefix];y=g["target"]
        assert q["source_step"]<g["target_step"]
        history=q["seen"]; known=set(history)
        base=history + [p for p in q["path"] if p not in known]
        choose=sorted(set(q["edges"])-known-set(base[:1]),key=base.index)[:2]
        guard=min(len(base),max(1,len(history)))
        seen_scores=[index_shift(base,choose,min(1,len(base)),y),index_shift(base,choose,guard,y),index_shift(base,q["placebo"],guard,y)]
        assert seen_scores==labeled[prefix]["ranks"][3:]
        assert all(index_shift(base,choose,guard,p)==i for i,p in enumerate(history,1))
    assert seen_queries==labels.keys()==labeled.keys()
    src=read("receipts.json.gz")
    assert len({(r["issue"],r["actor"]) for r in src})==len(src)==104
    assert sum(max(0,r["visits"]-1) for r in src)==len(seen_queries)
    old=json.load(gzip.open(HERE.parents[1]/"transfer/transfer-trials.json.gz","rt"))
    previous={(r["issue"],r["actor"],r["step"]):r["novel"] for r in old}
    ours={(r["issue"],r["actor"],r["target_step"]):r["novel"] for r in labels.values()}
    assert ours==previous
    print("PASS second index-shift grader, independent target steps, 104 source objects and all",len(ours),"matched openings")


if __name__=="__main__":
    main()
