"""Count stored source references and physically construct exact SQLite layouts; no target labels."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import random
import sqlite3
from statistics import mean
import tempfile
from forecast import HERE, inputs
from policy import atoms
from rank import read,write

def bootstrap(repo_cases):
    groups=defaultdict(list)
    for repo,delta in repo_cases:
        groups[repo].append(delta)
    gs=[groups[r] for r in sorted(groups)];sums=list(map(sum,gs));sizes=list(map(len,gs))
    rng=random.Random(680415);n=len(gs)
    bs=[]
    for _ in range(10000):
        ix=rng.choices(range(n),k=n)
        bs.append(sum(sums[i] for i in ix)/sum(sizes[i] for i in ix))
    bs.sort()
    return dict(mean=sum(sums)/sum(sizes),ci95=[bs[249],bs[9749]])

def sqlite_layout(dbfile,events,dedup):
    db=sqlite3.connect(dbfile)
    try:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA journal_mode=off")
        if dedup:
            db.execute("CREATE TABLE bodies(id INTEGER PRIMARY KEY, body BLOB NOT NULL)")
            db.execute("CREATE TABLE events(query INTEGER, sha BLOB, ref INTEGER NOT NULL, PRIMARY KEY(query,sha)) WITHOUT ROWID")
            unique=sorted({b for _,_,b in events})
            ids={b:i+1 for i,b in enumerate(unique)}
            db.executemany("INSERT INTO bodies VALUES (?,?)",[(n,b) for b,n in ids.items()])
            db.executemany("INSERT INTO events VALUES (?,?,?)",[(q,sha,ids[b]) for q,sha,b in events])
            sql="SELECT query,sha,body FROM events JOIN bodies ON bodies.id=events.ref ORDER BY query,sha"
        else:
            db.execute("CREATE TABLE events(query INTEGER, sha BLOB, body BLOB NOT NULL, PRIMARY KEY(query,sha)) WITHOUT ROWID")
            db.executemany("INSERT INTO events VALUES (?,?,?)",events)
            sql="SELECT query,sha,body FROM events ORDER BY query,sha"
        db.commit()
        assert list(db.execute(sql))==events
        pages=db.execute("PRAGMA page_count").fetchone()[0]
        assert pages*4096==dbfile.stat().st_size
        return dict(bytes=pages*4096,pages=pages,rows=len(events),unique_bodies=len({b for _,_,b in events}),
                    explicit_payload_bytes=sum(len(b) for _,_,b in events),unique_payload_bytes=sum(len(b) for b in {v for _,_,v in events}))
    finally:
        db.close()

def main(verify):
    panels=inputs();results={}
    with tempfile.TemporaryDirectory(prefix="r68-weighted-",dir=HERE.parents[3]) as tmp:
        for tag,panel in panels.items():
            forecasts=read(HERE/(tag+"-ranks.json.gz"))
            result={};all_events=[]
            for depth in ("5","10"):
                arms={}
                for name in ("all_controls","selected_only"):
                    events=[];stats=Counter();errors=Counter();set_errors=Counter();checks=Counter();cases=[]
                    searches=Counter()
                    for qi,(q,inputs_row) in enumerate(sorted(panel.items())):
                        ids,vecs,empty=atoms(inputs_row)
                        r=forecasts[q];p=r["cutoffs"][depth][name]
                        assert ids==r["ids"]
                        keep=set(p["kept"]);proof=p["proof"]
                        full,short=len(ids),len(keep)
                        stats.update(dict(tasks=1,positive_tasks=int(full>0),all_events=full,kept_events=short,
                                          positive_nonempty_no_op=empty,event_members=sum(len(v) for v in vecs),
                                          kept_members=sum(len(vecs[i]) for i in keep),tasks_with_saved_events=int(short<full),
                                          total_mandatory=proof["required"],certified_minima=int(proof["exact"]),
                                          upper_lower_gap_uncertified=short-proof["required"] if not proof["exact"] else 0,
                                          zero_retained_positive=int(short==0 and full>0)))
                        searches[proof["optional"]]+=1
                        stats["max_events_any_task"]=max(stats["max_events_any_task"],full)
                        for i,(sha,vector) in enumerate(zip(ids,vecs)):
                            # One unsigned byte each for pool index and anchor multiplicity, SHA is 20 binary bytes.
                            data=bytes(b for pair in vector for b in pair)
                            item=(qi,bytes.fromhex(sha),data)
                            if i in keep:
                                events.append(item)
                            if depth=="5" and name=="all_controls":
                                all_events.append(item)
                        for f,o in (("order_errors",errors),("set_errors",set_errors),("checks",checks)):
                            o.update(p["contract"][f])
                        stats["rows_with_order_error"]+=bool(p["contract"]["order_errors"])
                        stats["rows_with_set_error"]+=bool(p["contract"]["set_errors"])
                        cases.append((inputs_row["repo"],full-short))
                    costs={}
                    for shared in (False,True):
                        typ="shared" if shared else "direct"
                        file=Path(tmp)/f"{tag}-{depth}-{name}-{typ}.sqlite"
                        costs[typ]=sqlite_layout(file,events,shared)
                    arms[name]=dict(stats=dict(stats),queries=dict(checks),order_errors=dict(errors),set_errors=dict(set_errors),
                                    storage=costs,saved_events_per_query=bootstrap(cases),optional_distribution=dict(sorted(searches.items())))
                result[depth]=arms
            result["full_storage"]={typ:sqlite_layout(Path(tmp)/f"{tag}-full-{typ}.sqlite",all_events,typ=="shared") for typ in ("direct","shared")}
            results[tag]=result
    path=HERE/"measurement.json"
    if verify:
        import json
        assert read(path)==json.loads(json.dumps(results))
    else:
        write(path,results)
    for tag,r in results.items():
        a=r["5"]["all_controls"];b=r["5"]["selected_only"];s=a["stats"]
        print(tag,s["all_events"],s["kept_events"],s["certified_minima"],r["full_storage"]["direct"]["bytes"],a["storage"]["direct"]["bytes"],"selected-only affected",b["stats"]["rows_with_order_error"],flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
