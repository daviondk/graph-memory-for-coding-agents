"""Reconstruct raw byte receipts from the original path history with explicit eight-slot queues."""
from collections import Counter, defaultdict, deque
import argparse
from hashlib import sha256
from physical import HERE, PATHS, MODES, read, write


def length(numbers):
    prev=-1
    total=0
    for v in numbers:
        gap=v-prev-1
        assert gap>=0
        total+=max(1,(gap.bit_length()+6)//7)
        prev=v
    return total


def check(repo,stream,group,cases):
    fence=sum(2<=len(names)<=64 for _,names in stream)//2
    count=0
    ids={}
    recent=deque(maxlen=32)
    queue=defaultdict(lambda:deque(maxlen=8))
    bodies={}
    checks=Counter()
    for t,(sha,paths) in enumerate(stream):
        names=paths if len(paths)<=64 else []
        active=t>=64 and len(names)>=2 and count>=fence
        for mode,case in cases.items():
            row=case["rows"][t]
            assert ("read" in row)==active
        if active:
            anchor=ids.get(names[int(sha,16)%len(names)],-1)
            hist=list(queue.get(anchor,()))
            joint=[j for j in hist if len(bodies[j])>=2]
            expected=Counter(x for j in joint for x in bodies[j] if x!=anchor)
            tie=Counter(x for members in recent for x in members)
            ranked=sorted((i for i in ids.values() if i!=anchor),key=lambda i:(-expected[i],-tie[i],i))[:8]
            for mode,case in cases.items():
                row=case["rows"][t]
                assert row["rank"]==[[i,expected[i]] for i in ranked]
                cost=row["read"]
                body_ids=hist if mode=="dense" else joint
                if mode=="packed":
                    source=length(joint)+int(bool(joint))
                elif mode=="split":
                    source=length(joint)
                elif mode.endswith("join"):
                    source=0
                else:
                    source=length(hist)
                total=sum(length(bodies[j]) for j in body_ids)
                assert cost.get("posting_bytes",0)==source and cost.get("event_bytes",0)==total
                assert cost.get("primary_bytes",0)==source+total
                assert cost.get("event_rows",0)==len(body_ids)
                if mode.endswith("join"):
                    udf_refs=hist if mode=="dense_join" else joint
                    assert cost.get("udf_input_bytes",0)==length(udf_refs)
                checks["rank_and_read_receipts"]+=1
        current=sorted(ids.setdefault(n,len(ids)) for n in names)
        if current:
            bodies[t]=current
        counters={mode:Counter() for mode in MODES}
        for i in current:
            old=list(queue[i])
            previous=[j for j in old if len(bodies[j])>1]
            queue[i].append(t)
            new=list(queue[i])
            positive=[j for j in new if len(bodies[j])>1]
            for mode,ledger in counters.items():
                sparse=mode in ("split","split_join","packed")
                before,after=(previous,positive) if sparse else (old,new)
                ledger["posting_read"]+=length(before)+int(bool(before) and mode=="packed")
                if after:
                    ledger["upserts"]+=1
                    ledger["posting_written"]+=length(after)+int(mode=="packed")
                elif before:
                    ledger["deletes"]+=1
                else:
                    ledger["zero_update_skipped"]+=1
                if mode in ("split","split_join"):
                    ledger["mask_integers_read"]+=int(bool(before))
                    ledger["mask_integers_written"]+=int(bool(after))
        for mode,case in cases.items():
            got=case["rows"][t]["write"]
            assert all(got.get(k,0)==counters[mode][k] for k in (
                "posting_read","posting_written","upserts","deletes","zero_update_skipped",
                "mask_integers_read","mask_integers_written"))
            checks["write_receipts"]+=1
        recent.append(current)
        count+=int(len(names)>=2)
    return dict(checks)


def run():
    report={}
    for tag in ("development","fresh"):
        archive=read(HERE/(tag+"-operations.json.gz"))
        summary=Counter()
        for group in archive["sources"]:
            source=PATHS[group]
            assert sha256(source.read_bytes()).hexdigest()==archive["sources"][group]
            for repo,stream in read(source).items():
                checked=check(repo,stream,group,archive["runs"][group+"/"+repo])
                summary.update(checked)
        report[tag]=dict(summary)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    evidence=run()
    archive=HERE/"audit.json"
    if args.verify:
        assert evidence==read(archive)
    else:
        write(archive,evidence)
    print(evidence)
