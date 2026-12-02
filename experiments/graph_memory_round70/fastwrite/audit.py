"""Verify the dominated-update bound, stored bytes, real mask unions and branch coverage."""
import argparse
from collections import Counter
import hashlib
import importlib.util
from itertools import product
from pathlib import Path
import random

from guard import HERE,writer
from online import H,K,R69,codec,panels

spec=importlib.util.spec_from_file_location("live_ground_truth",HERE.parent/"live/audit.py")
literal=importlib.util.module_from_spec(spec)
spec.loader.exec_module(literal)


def check_streams(label,streams,check_windows):
    states={name:writer(name) for name in ("tagged","off","guard")}
    offline={(s,t):codec.pack(b) for s,t,b in codec.prepare(streams,"exceptions")[1]}
    counts=Counter()
    digest=hashlib.sha256()
    for sid,seq in enumerate(streams):
        reached={}
        last={}
        for t,(den,paths) in enumerate(seq):
            origin=max(0,(t//H-1)*H)
            for idx,file in enumerate(paths):
                counts["positions"]+=1
                if idx<K:
                    counts["heads"]+=1
                    continue
                counts["tail_positions"]+=1
                counts["baseline_predecessor_visits"]+=idx
                prev=last.get(file,-1)
                prior=reached.get(file,-1)
                if prev<origin or prev<=prior:
                    counts["bound_skips"]+=1
                    why="no_retained_previous" if prev<origin else "dominated"
                    counts[why]+=1
                    counts["saved_predecessor_visits"]+=idx
                else:
                    counts["computed_tail_positions"]+=1
            all_blobs=[enc.append(sid,t,den,paths) for enc in states.values()]
            assert all(b==offline[sid,t] for b in all_blobs)
            digest.update(codec.encode_list((sid,t,len(all_blobs[0])))+all_blobs[0])
            reference=states["tagged"].index
            assert all(enc.index.deadlines==reference.deadlines and enc.index.occurrences==reference.occurrences
                       for enc in states.values())
            assert reference.origin==origin
            reached=reference.deadlines.copy()
            last.update({f:t for f in paths})
            counts["events"]+=1
            counts["bitmap_compactions"]+=bool(t>=2*H and t%H==0)
            if not check_windows:
                continue
            for left in range(max(0,t-H+1),t+1):
                window=seq[left:t+1]
                exhaustive=label!="topics" or len(window)<=6
                expected,n=literal.truth(window,exhaustive)
                for enc in states.values():
                    assert set(expected)==enc.index.get(t-left+1)
                counts["exhaustive_masks" if exhaustive else "canonical_masks"]+=n
                counts["windows"]+=1
    counts["compared_predecessors"]=counts["baseline_predecessor_visits"]-counts["saved_predecessor_visits"]
    return dict(counts=dict(counts),rows_sha256=digest.hexdigest())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    results=codec.read(HERE/"results.json")
    audits={}
    for label,streams in panels():
        audits[label]=check_streams(label,streams,True)
        if label in results["wal"]:
            assert results["wal"][label]["guard"]["volumes"]["rows_hash"]==audits[label]["rows_sha256"]
    # Constructed corner cases: never seen, previous appearance tying its old threshold,
    # swapped order, intervening support, and recurrence after two bitmap compactions.
    cases=[(1,2,3,4),(1,2,3,5),(4,2,1,3),(5,4,1,2)]
    micro=[[(4,es) for es in seq] for seq in product(cases,repeat=4)]
    audits["constructed"]=check_streams("constructed",micro,True)
    delayed=[[(4,(1,2,3,9))]+[(4,(1,2,3,4))]*34+[(4,(1,2,3,9)),(4,(3,1,2,9))]]
    audits["dormant"]=check_streams("dormant",delayed,False)
    assert audits["topics"]["counts"]["bitmap_compactions"]>=2 and audits["dormant"]["counts"]["bitmap_compactions"]>=1
    c=audits["constructed"]["counts"]
    assert c["computed_tail_positions"] and c["dominated"] and c["no_retained_previous"]
    codec.save(HERE/"audit.json",audits,args.verify)
    print({k:(v["counts"]["saved_predecessor_visits"],v["counts"]["baseline_predecessor_visits"]) for k,v in audits.items()})
