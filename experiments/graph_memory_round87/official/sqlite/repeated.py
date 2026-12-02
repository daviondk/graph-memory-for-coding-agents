"""Directly repeat each CountFloor packet request with and without a result cache."""
import argparse
from hashlib import sha256
import sqlite3

from measure import HERE, R56, SOURCES, read, store, Store
from archive import Reader

ZERO = dict(vm=0,statements=0,returned=0,changed=0)


def receive(packets, lengths):
    c=Reader(lengths,"count_tail",packets[0])
    for packet in packets[1:]:
        c.advance(packet,2)
    return c.certified(5)


def run():
    reference=read(HERE/"per_query.json.gz")
    roster=read(R56/"roster.json")
    catalog=read(R56/"catalog.json.gz")
    ranks=read(R56/"publisher.json.gz")
    items={}
    for q,r in sorted(roster.items()):
        if not r["eligible"]:
            continue
        paths=catalog[r["base"]]
        index={p:i for i,p in enumerate(paths)}
        lists=[[index[f] for f in ranks[q][s]] for s in SOURCES]
        seq=list(enumerate(lists))+[(0,lists[3]),(0,lists[0]),(1,[]),(1,lists[1]),(1,lists[1])]
        runs={}
        for mode in ("group","incremental"):
            for cache in (False,True):
                db=Store(mode)
                try:
                    db.setup()
                    previous=None
                    lengths=[0]*4
                    counts=dict(update_vm=0,update_sql=0,read_vm=0,read_sql=0,lookups=0,cached=0,bytes=0,peak_packet_cache=0)
                    for i,(source,row) in enumerate(seq):
                        event=reference[q]["plans"][mode]["events"][i]
                        changed,writes=db.measured(db.update,source,row)
                        assert changed==event["changes"]
                        counts["update_vm"]+=writes["vm"]
                        counts["update_sql"]+=writes["statements"]
                        if changed["changed_slots"]:
                            previous=None
                        lengths[source]=len(row)
                        for _ in range(2):
                            if cache and previous is not None:
                                packets=previous
                                visits=ZERO
                                counts["cached"]+=1
                            else:
                                (ans,packets,entries),visits=db.measured(db.query,lengths)
                                assert entries==event["result"]["entries"]
                                counts["lookups"]+=1
                                if cache:
                                    previous=packets
                            assert receive(packets,lengths)==event["result"]["rank"]
                            assert sha256(b"".join(packets)).hexdigest()==event["result"]["sha256"]
                            counts["read_vm"]+=visits["vm"]
                            counts["read_sql"]+=visits["statements"]
                            n=sum(map(len,packets))
                            counts["bytes"]+=n
                            if cache:
                                counts["peak_packet_cache"]=max(counts["peak_packet_cache"],n)
                    runs[mode+("_cached" if cache else "_direct")]=counts
                finally:
                    db.db.close()
        items[q]=runs
    totals={arm:{key:sum(row[arm][key] for row in items.values()) for key in counts}
            for arm in runs}
    assert len({r["bytes"] for r in totals.values()})==1
    return items,dict(n=len(items),sqlite=sqlite3.sqlite_version,physical=totals)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    samples,summary=run()
    if args.verify and read(HERE/"repeat_results.json")["sqlite"]!=sqlite3.sqlite_version:
        print("Exact packets reproduced. Physical counts require SQLite",read(HERE/"repeat_results.json")["sqlite"])
    else:
        store(HERE/"repeat_items.json.gz",samples,args.verify)
        store(HERE/"repeat_results.json",summary,args.verify)
    print(summary)
