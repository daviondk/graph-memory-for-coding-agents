"""Replay selected draws independently at event-column level and verify every SHA and statistic numerator."""
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"path_control"))
from audit import profile, sim
from rank import INPUT, read

SELECTED=(63069001,63069250,63069500,63069750,63069999)


def reference(q,row,seed):
    anchor=set(row["anchors"])
    paths=row["paths"]
    mobile=[p for p in paths if p not in anchor]
    equivalent=defaultdict(list)
    structural={}
    for p in mobile:
        s=max((sim(profile(p),profile(a)) for a in anchor),default=(0,)*5)
        equivalent[s].append(p)
        structural[p]=s
    replacement={}
    for members in equivalent.values():
        members.sort()
        salt=json.dumps([seed,row["repo"],members],ensure_ascii=True,separators=(",",":")).encode()
        shuffled=members.copy()
        random.Random(int(sha256(salt).hexdigest(),16)).shuffle(shuffled)
        replacement.update(zip(shuffled,members))
    history=Counter()
    for episode_list in row["events"]:
        for sha,extent,positions in episode_list:
            original=[paths[i] for i in positions]
            altered=[replacement[p] for p in original]
            assert len(set(altered))==len(original)
            assert Counter(structural[p] for p in original)==Counter(structural[p] for p in altered)
            history.update(altered)
    score={}
    for j,p in enumerate(paths):
        if p in anchor:
            continue
        score[p]=Fraction(1,9+j)
        if any(structural[p]):
            score[p]+=Fraction(1,9+sum(v>structural[p] for v in structural.values()))
        if history[p]:
            score[p]+=Fraction(1,9+sum(history[path]>history[p] for path in mobile))
    ranked=iter(sorted(mobile,key=lambda p:-score[p]))
    return bytes(paths.index(p if p in anchor else next(ranked)) for p in paths[:5])


def audit():
    tasks=read(INPUT)
    records=read(HERE/"draws.json.gz")
    m=read(HERE/"manifest.json.gz")
    data=gzip.decompress((HERE/"predictions.bin.gz").read_bytes())
    totals=[]
    real=sum(records["observed_repo_units"])
    all_ids=m["tasks"]
    for k,row in enumerate(records["draws"]):
        block=data[5*len(all_ids)*k:5*len(all_ids)*(k+1)]
        assert sha256(block).hexdigest()==row["sha256_top5_by_id"]
        totals.append(sum(row["project_units"]))
        if row["seed"] in SELECTED:
            expected=b"".join(reference(q,tasks[q],row["seed"]) for q in all_ids)
            assert expected==block
    n_ge=sum(n>=real for n in totals)
    outcome=read(HERE/"results.json")
    assert n_ge==outcome["query_weighted"]["n_ge"] and (1+n_ge)/1000==outcome["query_weighted"]["mc_p_right"]
    print("Individually verified",len(totals),"SHA-256 digests and",len(all_ids)*len(SELECTED),
          "independent event-level top-5 receipts.")


if __name__=="__main__":
    audit()
