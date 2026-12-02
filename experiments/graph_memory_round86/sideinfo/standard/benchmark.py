"""Cross actual causal SQLite reads with row-conditioned baseline menus."""
import argparse
from collections import Counter
import importlib.util
from pathlib import Path
import random
import sys
import zlib

import numpy as np
from alternatives import FIRST, RELATIVE, decode, images

HERE=Path(__file__).resolve().parent
PARENT=HERE.parent
spec=importlib.util.spec_from_file_location("r86_shared_response",PARENT/"evaluate.py")
base=importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

codec_without_preset=[m for m in range(FIRST,RELATIVE) if (m-FIRST)%3==0]
all_zlib=list(range(FIRST,RELATIVE))
MENUS={
    "old": list(range(4)),
    "token": list(range(5)),
    "zlib_no_preset": list(range(4))+codec_without_preset,
    "zlib": list(range(4))+all_zlib,
    "relative_zlib": list(range(4))+all_zlib+[RELATIVE],
    "union": list(range(RELATIVE+1)),
}
CONTRASTS=(("token","zlib"),("token","relative_zlib"),("union","relative_zlib"),
           ("zlib","zlib_no_preset"),("relative_zlib","zlib"),("token","old"))


def properties():
    rng=random.Random(860816)
    checks=0
    for i in range(130):
        size=rng.choice([1,2,7,9,15,16,19,32,63])
        n=rng.choice([1,2,5,12,25])
        words=rng.sample(range(1,2**52-1),size)
        if i%2==0:
            words[0]=0
        if size>1:
            words[-1]=2**52-1
        q=rng.choice(words)
        keys=sorted(rng.sample(range(1,301),n))
        widths=[0]*301
        known,received={},[]
        any_row=None
        for key in keys:
            if any_row and rng.random()<.30:
                arr=list(any_row)
                if rng.random()<.50:
                    rng.shuffle(arr)
            else:
                d=rng.randint(1,min(20,size))
                arr=rng.sample([w for w in words if w!=q],d-1)
                arr.insert(rng.randrange(d),q)
                any_row=arr
            row=tuple(arr)
            widths[key]=len(row)
            if rng.randrange(2):
                known[key]=row
            else:
                received.append((key,row))
        for mode,body in images(received,q,known).items():
            assert decode(body,widths,q,dict(reversed(list(known.items()))))==received
            checks+=1
    # More than 32 KiB of independently recoverable history, nontrivial final dictionary.
    q=0
    known={i:(q,*range(1+i*16,17+i*16)) for i in range(360)}
    target=[(360,known[359]),(361,(2**52-1,q,1,16,9,23))]
    widths=[17]*361+[6]
    for mode,img in images(target,q,known).items():
        assert decode(img,widths,q,known)==target
        checks+=1
    return checks


def per_read(plan,q,server,meter):
    local,maybe=base.classify(plan,q)
    found=dict(local)
    if maybe:
        pred=base.choose(q,maybe,local)
        packet=pred.packet(q)
        probe,server_pred=base.parse(packet)
        actual=server.query(probe)
        selected,anchors=[],{}
        for key,body in actual:
            k=int.from_bytes(key,"big")
            row=base.previous.unraw(body,base.widths(plan)[k])
            if server_pred.admits(k):
                selected.append((k,row))
            else:
                anchors[k]=row
        own={k:row for k,row in local.items() if not pred.admits(k)}
        assert anchors==own
        options=images(selected,probe,anchors)
        chosen={}
        decoded={}
        for mode,body in options.items():
            decoded[mode]=decode(body,base.widths(plan),q,own)
            assert decoded[mode]==selected
            meter["fixed_"+str(mode)]+=len(packet)+len(body)
        for label,valid in MENUS.items():
            mode=min(valid,key=lambda k:(len(options[k]),k))
            chosen[label]=len(options[mode])
            meter[label]+=len(packet)+chosen[label]
            meter["choice_"+label+"_"+(str(mode) if selected else "empty")]+=1
        for a,b in CONTRASTS:
            if chosen[a]!=chosen[b]:
                meter[f"queries_{a}_{'shorter' if chosen[a]<chosen[b] else 'longer'}_{b}"]+=1
        meter.update(selects=1,request=len(packet),returned=len(selected),excluded=len(anchors),
                     sql_blob=sum(len(body) for k,body in actual),
                     returned_blob=sum(len(body) for k,body in actual if server_pred.admits(int.from_bytes(k,"big"))))
        found.update(decoded[min(MENUS["union"],key=lambda k:(len(options[k]),k))])
    for key,row in sorted(found.items()):
        if isinstance(plan,base.InternPool) or len(row)>4:
            plan.admit(key,row)
    return sorted(found.items())


def finalize(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860816).integers(len(groups),size=(10000,len(groups)))
    counts=np.bincount(ids)[draws].sum(axis=1)
    results={}
    for budget in map(str,base.BUDGETS):
        results[budget]={}
        for name in base.MODES:
            total=Counter()
            for r in rows:
                total.update(r["by_budget"][budget][name])
            estimates={}
            for a,b in CONTRASTS:
                def cost(r):
                    scores=r["by_budget"][budget][name]
                    return (scores.get(a,0)-scores.get(b,0))/r["reads"]
                diff=np.array([cost(r) for r in active])
                resamples=np.bincount(ids,weights=diff)[draws].sum(axis=1)/counts
                estimates[a+"-"+b]=dict(mean=float(diff.mean()),ci95=np.quantile(resamples,[.025,.975]).tolist(),
                    wins=int((diff<0).sum()),ties=int((diff==0).sum()),losses=int((diff>0).sum()))
            results[budget][name]=dict(totals=dict(total),contrasts=estimates)
    return dict(sessions=len(rows),active=len(active),projects=len(groups),reads=sum(r["reads"] for r in rows),
                answers=sum(r["answers"] for r in rows),budgets=results)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    parser.add_argument("--transfer",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("upstream checks need Python without -O")
    samples=properties()
    from itertools import chain
    from routes import inputs
    frozen=base.read((PARENT/"transfer" if args.transfer else PARENT)/"task_metrics.json.gz")
    streams=inputs() if args.transfer else chain(base.stream(False),base.stream(True))
    # Keep the authoritative R86 clients, SQLite trace counters, full-history checks
    # and projection. Only replace scoring of the common returned payload in memory.
    base.one_sided=per_read
    ledger={}
    for panel,sid,task,project,records in streams:
        key=panel+"/"+sid
        old=frozen[key]
        row=base.replay(records)
        assert (row["reads"],row["answers"])==(old["reads"],old["answers"])
        for cap in map(str,base.BUDGETS):
            for name in base.MODES:
                m=row["by_budget"][cap][name]
                prior=old["by_budget"][cap][name]
                fields=(("old","control"),("token","shared"),("selects","selects"),("request","request"),
                        ("returned","returned"),("excluded","excluded"),("sql_blob","sql_blob"),("returned_blob","returned_blob"))
                assert all(m.get(a,0)==prior.get(b,0) for a,b in fields)
        ledger[key]=dict(panel=panel,task=task,project=project,**row)
    assert set(ledger)==set(frozen)
    result={panel:finalize([r for k,r in sorted(ledger.items()) if r["panel"]==panel])
            for panel in sorted({r["panel"] for r in ledger.values()})}
    result["property_roundtrips"]=samples
    result["zlib_version"]=zlib.ZLIB_RUNTIME_VERSION
    suffix="_transfer" if args.transfer else ""
    base.save(HERE/("task_metrics"+suffix+".json.gz"),ledger,args.verify)
    base.save(HERE/("results"+suffix+".json"),result,args.verify)
    for panel in sorted({r["panel"] for r in ledger.values()}):
        cell=result[panel]["budgets"]["32"]["InternPool"]
        print(panel,{m:cell["totals"][m] for m in MENUS}, cell["contrasts"]["token-relative_zlib"])
    print("Validated",samples,"synthetic codec roundtrips")


if __name__=="__main__":
    main()
