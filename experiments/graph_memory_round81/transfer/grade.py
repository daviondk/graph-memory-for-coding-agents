"""Join frozen slates to the official old-side projection; resample entire repositories."""
import argparse
from collections import Counter, defaultdict
from math import ceil
from random import Random
from predict import ARMS, EXP, HERE, INPUTS, R74, digest, read, save

PAIRS=(("Cover","Frequency"),("Cover","Attract"),("Cover","AnchorOnly"),("Cover","TailCover"),
       ("Cover","ShuffleCover"),("Recent2","Frequency"),("TailCover","TailCount"))

def metrics(ranking,gold):
    pos=next((i for i,p in enumerate(ranking,1) if p in gold),0)
    return [int(pos==1),int(pos>0),6//pos if pos else 0,len(set(ranking)&gold),len(ranking)]

def compare(scores,assignments,policy_a,policy_b,scope_a,scope_b,draws,projects):
    blocks=defaultdict(list)
    changed=0
    for r in scores:
        uid,repo=r["id"],r["repo"]
        a=r["panels"][scope_a][policy_a][1]
        b=r["panels"][scope_b][policy_b][1]
        blocks[repo].append(a-b)
        p=assignments[uid]["panels"]
        changed+=set(p[scope_a]["arms"][policy_a])!=set(p[scope_b]["arms"][policy_b])
    groups=[(sum(blocks[g]),len(blocks[g])) for g in projects]
    d=sum(s for s,n in groups)
    n=sum(n for s,n in groups)
    samples=sorted(sum(groups[i][0] for i in ix)/den for ix,den in draws)
    leave=[(d-s)/(n-c) for s,c in groups]
    all_d=[x for ds in blocks.values() for x in ds]
    return dict(delta=d/n,ci95=[samples[ceil(len(samples)*q)-1] for q in (.025,.975)],
                win=all_d.count(1),loss=all_d.count(-1),tie=all_d.count(0),changed_sets=changed,
                repos_positive=sum(s>0 for s,c in groups),repos_negative=sum(s<0 for s,c in groups),
                leave_one_repo=[min(leave),max(leave)],
                informative_repos={g:dict(win=ls.count(1),loss=ls.count(-1)) for g,ls in sorted(blocks.items()) if any(ls)})

def run(verify):
    for name,pin in read(HERE/"seal.json").items():
        assert digest((EXP/name).read_bytes())==pin,name
    archive=read(HERE/"predictions.json.gz")
    pred=archive["rows"]
    assignments={r["id"]:r for r in pred}
    label_file=R74/"official/observed.json.gz"
    truth={digest(r["id"])[:16]:set(r["gold"]) for r in read(label_file)}
    assert set(truth)==set(assignments) and len(pred)==111 and sum(map(len,truth.values()))==173
    scores=[dict(id=r["id"],repo=r["repo"],gold=len(truth[r["id"]]),
                 panels={sc:{m:metrics(a,truth[r["id"]]) for m,a in p["arms"].items()} for sc,p in r["panels"].items()})
            for r in pred]
    repos=sorted({r["repo"] for r in pred})
    assert len(repos)==90
    sizes=Counter(r["repo"] for r in pred)
    n_by_repo=[sizes[g] for g in repos]
    rng=Random(810417)
    draws=[]
    for _ in range(10000):
        indices=rng.choices(range(len(repos)),k=len(repos))
        draws.append((indices,sum(n_by_repo[i] for i in indices)))
    output={}
    for sc in ("card","frontier"):
        arms={}
        for m in ARMS:
            hit1,hit3,rr,found,slots=map(sum,zip(*(r["panels"][sc][m] for r in scores)))
            arms[m]=dict(hit1=hit1,hit3=hit3,mrr3=rr/(6*len(pred)),found=found,recall=found/173,slots=slots)
            assert slots==271
        contrasts={a+"-"+b:compare(scores,assignments,a,b,sc,sc,draws,repos) for a,b in PAIRS}
        cost=Counter()
        for row in pred:
            uid=row["id"]
            p=row["panels"][sc]
            pool=set(p["pool"])
            cost.update(queries=1,candidate_positions=len(pool),sets_enumerated=p["combinations"],
                        incidents=p["incident_edges"],recent_incidents=p["tail_edges"],
                        nonempty=bool(pool),pool_oracle=bool(pool & truth[uid]),pool_gold=len(pool & truth[uid]),
                        replaceable=len(pool)>row["slots"] and row["slots"]>=2)
            cost.update({"shuffle_"+k:v for k,v in p["shuffle"].items()})
        output[sc]=dict(arms=arms,contrasts=contrasts,read_counts=cost)
    assert output["card"]["arms"]["Frequency"]["hit3"]==68 and output["card"]["arms"]["Frequency"]["found"]==80
    writer=archive["writer_full"]
    row_bytes=16*writer["unique_paths"]
    logical=dict(frequency=row_bytes,frequency_and_last_two=row_bytes+8*writer["tail_incidences"],
                 frequency_and_all=row_bytes+8*writer["incidences"],
                 additional_counted_undirected_pairs=24*writer["unique_pairs"])
    result=dict(tasks=len(pred),repos=len(repos),gold=173,panels=output,writer=writer,logical_bytes=logical,
                input_bytes={k:v.stat().st_size for k,v in INPUTS.items()},gold_sha256=digest(label_file.read_bytes()),
                predictions_bytes=(HERE/"predictions.json.gz").stat().st_size,
                scope_contrasts={m:compare(scores,assignments,m,m,"frontier","card",draws,repos) for m in ("Frequency","Cover","Recent2")})
    save("scores.json.gz",scores,verify)
    save("results.json",result,verify)
    print("Primary paired Hit@3:",result["panels"]["card"]["contrasts"]["Cover-Frequency"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
