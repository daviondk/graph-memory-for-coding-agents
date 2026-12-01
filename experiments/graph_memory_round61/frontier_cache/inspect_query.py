"""Inspect a measured click: reconstruct client state from approved writes and recorded RPCs."""
import argparse
import json
from pathlib import Path
from collections import Counter
from certificates import Client, POST, parse, best, decode
from run_cache import R60, HERE, prepare, load
from run_lazy import identifiers


def inspect(repo, mode, budget, include_state=False):
    stream = load(R60/"panel/events.json.gz")[repo]
    ops,_ = prepare(stream,"B")
    anchor_keys = iter(identifiers(stream,"B"))
    reference=load(HERE.parent/"frontier/frames.json.gz")[repo]["rows"]
    local_archive=load(HERE/"transfer-frames.json.gz")["cases"][f"r60/{budget}/lexicographic/{repo}"]["records"]
    client = Client(budget,"lexicographic")
    cursor = 0
    count = 0
    fence = sum(op[0]=="w" for op in ops)//2
    for op in ops:
        if op[0]=="w":
            if cursor >= fence:
                client.update(op[3])
            cursor += 1
            continue
        _,sha,path=next(anchor_keys)
        if cursor < fence:
            continue
        _, f,tie,prior,expected=op
        row=reference[count]
        saved=local_archive[count]
        assert row["prefix"]==cursor and row["anchor"]==f

        def exchange(_f,_tie,_prior):
            req,reply=bytes.fromhex(row["request"]),bytes.fromhex(row["response"])
            scores,fmt=decode(reply)
            return best(scores,_f,_tie,_prior),req,reply,fmt

        packet=client.cache.items.get((POST,f))
        state=parse("lexicographic",packet) if packet is not None else None
        rank,action,req,reply=client.query(f,tie,prior,exchange)
        assert action==saved["reason"] and rank==expected
        assert req.hex()==saved["req"] and reply.hex()==saved["reply"]
        count+=1
        if state is None or action!=mode:
            continue
        scores,b,extra=state
        top=best(scores,f,tie,prior)
        kth_id,kth=top[-1]
        rivals=[dict(id=i,upper=b+n,priority=tie[i]) for i,n in sorted(extra.items()) if b+n>=kth]
        example = dict(repository=repo,path=path,commit=sha,append_prefix=cursor,record_bytes=len(packet),
                    known_scores=len(scores),base=b,changed_unknowns=len(extra),
                    upper=b+max(extra.values(),default=0),kth=dict(id=kth_id,score=kth,priority=tie[kth_id]),
                    rivals_at_or_above_cutoff=rivals,action=action,rank=rank,request_bytes=len(req),
                    reply_bytes=len(reply),uncached_bytes=(len(row["request"])+len(row["response"]))//2)
        if include_state:
            example.update(anchor=f,scores=dict(scores),increments=dict(extra),prior=dict(tie))
        return example
    return None


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",default="python-poetry/tomlkit")
    parser.add_argument("--kib",type=int,choices=(1,4),default=1)
    parser.add_argument("--decision",choices=("local","local_tie","bound"),default="local_tie")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if args.verify:
        examples=load(HERE/"examples.json")
        for example in examples:
            observed = inspect(example["repository"],example["action"],1024)
            assert json.loads(json.dumps(observed)) == example
        print("Examples reproduced",len(examples))
    else:
        ans=inspect(args.repo,args.decision,1024*args.kib)
        print(json.dumps(ans,indent=2,ensure_ascii=False) if ans is not None else "No such decision in this repository.")

if __name__=="__main__":
    main()
