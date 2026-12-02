"""Rebuild binary layouts and verify the small windows by enumerating every source mask."""
import argparse
from hashlib import sha256
import json
from math import lcm

from run import data,persist
from storage import HERE,H,K,PLANS,prepare


def varint(number):
    digits=[]
    while True:
        number,low=divmod(number,128)
        digits.append(low+128 if number else low)
        if not number:
            return bytes(digits)


def decode_one(buf,offset):
    result=0
    scale=1
    while True:
        byte=buf[offset]
        offset+=1
        result+=(byte%128)*scale
        if byte<128:
            return result,offset
        scale*=128


def integers(data):
    i=0
    while i<len(data):
        x,i=decode_one(data,i)
        yield x


def literal_rank(window,mask):
    """Integer votes and an explicit comparator for the original stable tie order."""
    scale=lcm(*(den for den,_ in window))
    scores={}
    keys={}
    for j,(den,paths) in enumerate(window):
        if mask&(1<<j):
            for idx,file in enumerate(paths):
                scores[file]=scores.get(file,0)+scale//den
                keys[file]=(-j,idx)
    return sorted(scores,key=lambda f:(-scores[f],*keys[f]))[:K]


def recover(streams):
    digests={}
    recovered={}
    for plan in PLANS:
        states,rows=prepare(streams,plan)
        assert states==[(s,t) for s,seq in enumerate(streams) for t in range(len(seq))]
        digest=sha256()
        for s,t,blob in rows:
            size,start=(0,0) if plan=="raw" else decode_one(blob,0)
            extra=blob[start:start+size]
            body=blob[start+size:]
            den,paths=streams[s][t]
            assert tuple(integers(body))==(den,*paths)
            assert body==b"".join(varint(v) for v in (den,*paths))
            digest.update(b"".join(varint(v) for v in (s,t,len(body)))+body)
            if plan=="exceptions":
                flat=list(integers(extra))
                assert len(flat)%2==0
                recovered[s,t]=(tuple(paths[:K]),list(zip(flat[::2],flat[1::2])))
        digests[plan]=digest.hexdigest()
    assert len(set(digests.values()))==1
    return recovered,digests


def run(label,streams,prior,old):
    stored,digests=recover(streams)
    assert prior["request_digest"]==old["request_answer_sha256"]
    assert all(v["source_sha256"]==digests[k] for k,v in prior["plans"].items())
    windows=masks=missed=omitted=0
    certificate=None
    for s,seq in enumerate(streams):
        for right in range(len(seq)):
            for left in range(max(0,right-(6 if label=="topics" else H)+1),right+1):
                win=seq[left:right+1]
                truth=set()
                for mask in range(1<<len(win)):
                    truth.update(literal_rank(win,mask))
                windows+=1
                masks+=1<<len(win)
                heads=set()
                extras=set()
                for t in range(left,right+1):
                    hs,pairs=stored[s,t]
                    heads.update(hs)
                    extras.update(f for f,age in pairs if t-age>=left)
                assert truth==heads|extras
                missing=sorted(truth-heads)
                missed+=bool(missing)
                omitted+=len(missing)
                if missing and certificate is None:
                    target=missing[0]
                    # Smallest witnessing mask by number of retained sources, then integer value.
                    mask=min((m for m in range(1<<len(win)) if target in literal_rank(win,m)),
                             key=lambda m:(m.bit_count(),m))
                    kept=[left+j for j in range(len(win)) if mask&(1<<j)]
                    new_id=1+max(x for _,ps in win for x in ps)
                    alternate=[(d,tuple(new_id if x==target else x for x in ps)) for d,ps in win]
                    assert [(d,p[:K]) for d,p in win]==[(d,p[:K]) for d,p in alternate]
                    winners=literal_rank(win,mask)
                    assert literal_rank(alternate,mask)==[new_id if f==target else f for f in winners]
                    alt_truth={f for m in range(1<<len(win)) for f in literal_rank(alternate,m)}
                    assert alt_truth==((truth-{target})|{new_id})
                    certificate=dict(session=s,left=left,right=right,file=target,kept_events=kept,
                                     source_positions=[seq[t][1].index(target)+1 for t in kept if target in seq[t][1]],
                                     source_denominators=[seq[t][0] for t in kept],ranked_files=winners,
                                     relabelled_id=new_id)
    if label!="topics":
        cnt=prior["head_only"]["counts"]
        assert (windows,missed,omitted)==(cnt["set_requests"],cnt["wrong_sets"],cnt["omitted_memberships"])
    return dict(sessions=len(streams),events=sum(map(len,streams)),max_events_per_session=max(map(len,streams)),
                source_bytes_sha256=digests["raw"],layouts_recovered=len(digests),windows=windows,
                literal_mask_rankings=masks,head_only_wrong=missed,head_only_omissions=omitted,
                first_counterexample=certificate)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    prior=json.loads((HERE/"results.json").read_text())
    old=json.loads((HERE.parent/"archive"/"pinned-results.json").read_text())
    audit={k:run(k,v,prior[k],old[k]) for k,v in data()}
    persist("audit.json",audit,args.verify)
    print(json.dumps(audit,indent=2))
