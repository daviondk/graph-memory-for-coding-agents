"""Verify every physical state and count all bytes; never save paths, raw traces or named blobs."""
from collections import Counter,defaultdict
from hashlib import sha256
from math import lcm
import sys
from sources import HERE,recover
from named_codec import pack,unpack,pools,var,membership,members,frontcode,frontread,Cursor
sys.path.insert(0,str(HERE.parent))
from io72 import save
from evaluate import reference,prepare


def independent(events,m):
    unit=lcm(*(d for d,_ in events))
    scores=Counter()
    tie={}
    for i,(d,ids) in enumerate(events):
        if m>>i&1:
            for j,p in enumerate(ids):
                scores[p]+=unit//d
                tie[p]=(-i,j)
    return sorted(scores,key=lambda p:(-scores[p],tie[p]))[:3]


def synthetic():
    names=sorted(v.encode() for v in ("scala/áxx.java","scala/é.java","scala/éc.java","猫/文.py"))
    cursor=Cursor(frontcode(names))
    assert frontread(cursor)==names and cursor.pos==len(cursor.data)
    for n in range(10):
        for mask in range(1<<n):
            keep=[i for i in range(n) if mask>>i&1]
            data=membership(n,keep)
            cur=Cursor(data)
            assert members(cur,n)==keep and cur.pos==len(data)
    for n,allowed in ((200,{4}), (200,set(range(200))-{180}), (150,set(range(0,150,2)))):
        cur=Cursor(membership(n,allowed))
        assert set(members(cur,n))==allowed


def audit(history,states):
    # Consecutive windows of at most 16 are the actual published query workload.
    worlds=answers=0
    for stop in range(1,len(history)+1):
        begin=max(0,stop-16)
        raw=history[begin:stop]
        candidates=[prepare(es[begin:stop]) for es in states.values()]
        for m in range(1<<len(raw)):
            y=independent(raw,m)
            for view in candidates:
                assert reference(view,m)[:3]==y
            worlds+=1
            answers+=len(candidates)
    return worlds,answers


def main():
    verify="--verify" in sys.argv
    synthetic()
    bank,source=recover()
    summaries=defaultdict(Counter)
    receipts=[]
    hashes=defaultdict(sha256)
    compare=defaultdict(Counter)
    total_check=Counter()
    for run,cases in sorted(bank.items()):
        for sid,history in sorted(cases.items()):
            catalog=sorted(set(p for _,rs in history for p in rs))
            ordinals={p:i for i,p in enumerate(catalog)}
            es=[(d,[ordinals[p] for p in rs]) for d,rs in history]
            groups=pools(es)
            states={}
            row=dict(run=run,session=sid,records={},unique={v:len(ids) for v,ids in groups.items()})
            for mode in ("standalone","shared"):
                for kind,keep in groups.items():
                    state,parts=pack(es,catalog,keep,mode=="shared")
                    decoded=unpack(state)
                    expected=[(d,[p for p in rs if ordinals[p] in keep]) for d,rs in history]
                    assert decoded==expected
                    key=(mode,kind)
                    states[key]=decoded
                    parts.update(bytes=len(state))
                    row["records"]["/".join(key)]=dict(parts,sha256=sha256(state).hexdigest())
                    for cohort in (run,"all"):
                        name="/".join((cohort,*key))
                        summaries[name].update(parts)
                        summaries[name]["sessions"]+=1
                        hashes[name].update(var(len(state))+state)
                for k,base in (("exact","raw"),("cohort","raw"),("exact","cohort")):
                    s=row["records"][mode+"/"+k]["bytes"]
                    b=row["records"][mode+"/"+base]["bytes"]
                    status="less" if s<b else "more" if s>b else "equal"
                    for cohort in (run,"all"):
                        compare["/".join((cohort,mode,k+"-"+base))][status]+=1
            row["worlds"],checks=audit(history,states)
            total_check[run+"/worlds"]+=row["worlds"]
            total_check[run+"/answers"]+=checks
            receipts.append(row)
    for k,h in hashes.items():
        summaries[k]["sha256_framed"]=h.hexdigest()
    assert len(receipts)==206
    save(HERE/"receipts.json.gz",receipts,verify)
    save(HERE/"results.json",dict(source=source,summaries=summaries,paired=compare,checks=total_check,
                                  synthetic="UTF-8 front code, empty, implicit, bit map, included and excluded subsets"),verify)
    for k,row in summaries.items():
        if k.startswith("all/"):
            print(k,row["bytes"],row["catalog"],row["membership"],row["body"])
    print(total_check)


if __name__=="__main__":
    main()
