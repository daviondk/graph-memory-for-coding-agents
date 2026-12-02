"""Independently replay every oracle mask with integer votes and explicit publication-order tie keys."""
import argparse
from collections import Counter
import gzip
import hashlib
from itertools import chain, islice
import json
from math import lcm
from pathlib import Path

HERE=Path(__file__).resolve().parent
SCALE=lcm(*range(1,21))


def read(p):
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix==".gz" else b)


def vote(events,allowed=None):
    candidates={x for _,_,lst in events for x in lst if allowed is None or x in allowed}
    def key(x):
        hits=[(-t,v.index(x),SCALE//n) for t,n,v in events if x in v]
        time,place,_=min(hits)
        return -sum(score for _,_,score in hits),time,place
    return sorted(candidates,key=key)[:2]


def visible(n,h,s,a):
    moves=list(dict.fromkeys(s+a))[:2]
    base=range(1,n+1)
    return list(islice(chain(islice(base,h),moves,(x for x in islice(base,h,None) if x not in moves)),3))


def fixtures():
    spare=[(0,1,[8])]
    events=[(1,1,[5]),(2,2,[5,6]),(3,1,[7])]
    keep=events[1:]
    assert vote(events)==[5,7] and vote(keep)==[7,5] and vote(spare+keep)==[7,8]
    weights=[(1,2,[7]),(2,10,[5])]
    assert vote(weights)==[7,5] and vote([(t,len(v),v) for t,_,v in weights])==[5,7]
    streams=[[(1,1,[2]),(2,2,[3,p])] for p in (4,5)]
    assert vote(streams[0])==vote(streams[1])==[2,3]
    assert vote(streams[0][1:])==[3,4] and vote(streams[1][1:])==[3,5]
    return dict(retained_after_removal=vote(keep),archive_after_removal=vote(spare+keep),
        protected_shared_support=5,original_denominator_order=vote(weights),
        same_aggregates=[2,3],after_same_withdrawal=[vote(v[1:]) for v in streams])


def check(folder):
    seal=read(folder/"seal.json")
    files=["bank.json.gz","spare.json.gz","oracle.json.gz"]
    for f in files:
        assert hashlib.sha256((folder/f).read_bytes()).hexdigest()==seal[f]["sha256"]
    bank,spare,oracle=[read(folder/f) for f in files]
    score=read(folder/"results.json.gz");stats={};streamhash=hashlib.sha256()
    for w,mode in enumerate(("fresh","stale")):
        tally=Counter()
        for key in sorted(bank):
            for row,extra,gold in zip(bank[key],spare[key],oracle[key],strict=True):
                step,source,n,h,imports,*windows=row
                assert step==extra[0]==gold[0]
                members=windows[w];older=extra[w+1]
                tids=[e[0] for e in older+members]
                assert tids==sorted(set(tids))
                assert len(members)<=3 and len(older)<=3
                for _,d,v in older+members:
                    assert 0<len(range(d))<=20 and len(v)<=d and len(v)==len(set(v)) and all(h<r<=n for r in v)
                oldpair=vote(members)
                for mask in range(1<<len(members)):
                    still=[v for j,v in enumerate(members) if not mask>>j&1]
                    for b,source_members in enumerate((still,(older+still)[-3:])):
                        search=vote(source_members)
                        computed=[search,visible(n,h,search,[]),visible(n,h,search,imports)]
                        assert computed==gold[w+1][mask][b]
                        streamhash.update(json.dumps([key,step,w,mask,b,computed],separators=(",",":")).encode()+b"\n")
                        tally["output_lists"]+=3
                    if mask.bit_count()==1:
                        correct=gold[w+1][mask][0][2]
                        tally["single"]+=1
                        tally["no_change_errors"]+=visible(n,h,oldpair,imports)!=correct
                        tally["clear_errors"]+=visible(n,h,[],imports)!=correct
                        tally["restricted_errors"]+=visible(n,h,vote(still,set(oldpair)),imports)!=correct
                        tally["replenished_diff"]+=correct!=gold[w+1][mask][1][2]
                        tally["new_winner"]+=bool(set(vote(still))-set(oldpair))
        ref=score[mode]["scopes"]["single"]
        assert tally["single"]==ref["n"] and tally["new_winner"]==ref["backup_after_vote"]
        for k,r in (("no_change_errors","unchanged"),("clear_errors","clear_search"),("restricted_errors","revote_old_winners")):
            assert tally[k]==ref["methods"][r]["combined_top3_errors"]
        assert tally["replenished_diff"]==ref["backfill_changes_top3"]
        stats[mode]=dict(tally)
    return dict(scopes=stats,integer_scale=SCALE,ordered_answers_sha256=streamhash.hexdigest(),synthetic_contract_checks=fixtures())


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--directory",type=Path,default=HERE)
    args=cli.parse_args()
    facts=check(args.directory)
    data=(json.dumps(facts,sort_keys=True,indent=2)+"\n").encode()
    file=args.directory/"audit.json"
    if args.verify:
        assert file.read_bytes()==data
    else:
        file.write_bytes(data)
    print(facts)
