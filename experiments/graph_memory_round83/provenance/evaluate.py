"""Execute frozen archive routes in SQLite and account for all grouped payloads."""
import argparse
from collections import Counter, defaultdict
from itertools import permutations
import random
import sqlite3
import statistics
import struct
import time
import sys
import platform
import cursor_reads
import routing as rt

PANELS=rt.PANELS+cursor_reads.PANELS
FUSED="SELECT data FROM evidence WHERE id=? AND EXISTS (SELECT 1 FROM posting WHERE source=? AND file=?)"
FETCH="SELECT data FROM evidence WHERE id=?"


def group_data(paths):
    return struct.pack("<"+"Q"*(1+len(paths)),len(paths),*paths)


def decode(buf):
    size=struct.unpack_from("<Q",buf)[0]
    return struct.unpack_from("<"+"Q"*size,buf,8)


def panel_sessions(panel):
    return cursor_reads.sessions(panel) if panel in cursor_reads.PANELS else rt.sessions(panel,False)


def database():
    db=sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE evidence(id INTEGER PRIMARY KEY,data BLOB NOT NULL); "
                     "CREATE TABLE posting(source INTEGER,file INTEGER,PRIMARY KEY(source,file)) WITHOUT ROWID;")
    return db


def query(db,action,index,target):
    if action=="skip":
        return ()
    if action=="gate":
        row=db.execute(FUSED,(index,index,target)).fetchone()
        return decode(row[0]) if row else ()
    if action=="fetch":
        paths=decode(db.execute(FETCH,(index,)).fetchone()[0])
        return paths if target in paths else ()
    raise ValueError(action)


def execute(db,records,name,model,trace=False):
    # Records supply a schedule and raw input events; no cached signature from preparation is used.
    policy=model.get(name)
    slots=()
    counts=Counter()
    outputs=[]
    for index,record in enumerate(records):
        paths=record.paths
        blob=group_data(paths)
        db.execute("INSERT INTO evidence VALUES (?,?)",(index,blob))
        if name!="AlwaysFetch":
            db.executemany("INSERT INTO posting VALUES (?,?)",((index,p) for p in paths))
        if policy:
            encoded=policy["code"][sum((p in paths)<<i for i,p in enumerate(slots))] if name!="Prior" else 0
            active_slots=slots
            slots=tuple(dict.fromkeys(paths+slots))[:3]
        if trace:
            counts.update(sources=1,archive_write_bytes=len(blob),postings=len(paths) if name!="AlwaysFetch" else 0,
                          dictionary_write_bytes=24 if policy else 0,
                          code_write_bytes=1 if policy and name!="Prior" else 0,
                          slot_tests=len(active_slots) if policy and name!="Prior" else 0)
        calls=[]
        for t,target in record.queries:
            if policy:
                position=rt.position(active_slots,target)
                op=rt.action(policy["book"][encoded][position],len(paths))
            else:
                op="gate" if name=="AlwaysGate" else "fetch"
            result=query(db,op,index,target)
            if trace:
                hit=target in paths
                rt.require(result==(paths if hit else ()),(name,"exact payload"))
                reads=1 if op!="skip" else 0
                bytes_read=len(blob) if op=="fetch" or (op=="gate" and hit) else 0
                counts.update(requests=1,hits=int(hit),outside=int(target not in record.slots),
                              statements=reads,index_lookups=int(op=="gate"),record_bytes=bytes_read)
                counts[op]+=1
                calls.append((t,op))
        if trace:
            outputs.append(calls)
    if trace:
        counts["read_cost"]=rt.HEADER*counts["statements"]+rt.INDEX*counts["index_lookups"]+counts["record_bytes"]
        counts["policy_cost"]=counts["read_cost"]+counts["dictionary_write_bytes"]+counts["code_write_bytes"]
    return counts,outputs


def interval(xs):
    rng=random.Random(830330)
    draws=sorted(sum(rng.choices(xs,k=len(xs)))/len(xs) for _ in range(10000))
    def q(p):
        ix=(len(draws)-1)*p
        i=int(ix)
        return draws[i]+(draws[min(i+1,len(draws)-1)]-draws[i])*(ix-i)
    return dict(mean=statistics.mean(xs),ci=[q(.025),q(.975)],
                improved=sum(x<0 for x in xs),worse=sum(x>0 for x in xs))


def compare(task_counts,left,right,key):
    vals=[]
    for t,arms in sorted(task_counts.items()):
        n=arms[left]["requests"]
        if n:
            vals.append((arms[left][key]-arms[right][key])/n)
    return interval(vals)


def study(verify):
    model=rt.read(rt.HERE/"router.json")
    forecasts=rt.read(rt.HERE/"forecasts.json.gz") | rt.read(rt.HERE/"native_forecasts.json.gz")
    report,ledger={},{}
    for panel in PANELS:
        task_counts=defaultdict(lambda:defaultdict(Counter))
        aggregates=defaultdict(Counter)
        projects=set()
        all_tasks=set()
        for sid,task,project,records in panel_sessions(panel):
            all_tasks.add(task)
            snapshot=forecasts[panel+"/"+sid]
            rt.require((task,project)==(snapshot["task"],snapshot["project"]),"roster")
            groups={}
            for name in list(sorted(model["routers"]))+["AlwaysGate","AlwaysFetch"]:
                db=database()
                statements=Counter()
                db.set_trace_callback(lambda stmt: statements.update([stmt.partition(" ")[0]]))
                try:
                    c,ops=execute(db,records,name,model["routers"],trace=True)
                finally:
                    db.close()
                rt.require(c["statements"]==statements["SELECT"],"native SQL statements")
                if name in model["routers"]:
                    j=sorted(model["routers"]).index(name)
                    expected=[[(t,o[j]) for t,_,o in entry["calls"]] for entry in snapshot["sources"]]
                    rt.require(ops==expected,"sealed routes")
                groups[name]=dict(c)
                task_counts[task][name].update(c)
                aggregates[name].update(c)
                if c["requests"]:
                    projects.add(project)
            ledger[panel+"/"+sid]=groups
        comparisons={}
        for left,right in (("Partition1","Coordinate1"),("Partition2","Coordinate2"),
                           ("Partition1","AlwaysGate"),("Partition1","AlwaysFetch"),("Partition1","Prior")):
            comparisons[left+"-"+right]={
                key:compare(task_counts,left,right,key) for key in ("read_cost","policy_cost")}
        report[panel]=dict(tasks=len(all_tasks),eligible_tasks=sum(t["Prior"]["requests"]>0 for t in task_counts.values()),
                           projects_with_queries=len(projects),plans=aggregates,contrasts=comparisons)
    rt.store("counts.json.gz",ledger,verify)
    rt.store("results.json",report,verify)
    for panel,r in report.items():
        a=r["plans"]
        print(panel,r["eligible_tasks"],a["Prior"]["requests"],
              {p:a[p]["policy_cost"] for p in ("Partition1","Coordinate1","Partition2","Coordinate2","AlwaysGate","AlwaysFetch")},
              r["contrasts"]["Partition1-Coordinate1"]["policy_cost"])


def bind_cpu():
    sys.path.insert(0,str(rt.EXP/"graph_memory_round82/stream"))
    from study import affinity
    return affinity(6)[0]


def timing(verify):
    names=("Partition1","Coordinate1","AlwaysGate","AlwaysFetch")
    model=rt.read(rt.HERE/"router.json")["routers"]
    meta=rt.read(rt.HERE/"sql_times.json.gz") if verify else dict(cpu=bind_cpu(),python=platform.python_version(),
                                                               sqlite=sqlite3.sqlite_version,rows={})
    out={}
    for panel in PANELS:
        tasks=defaultdict(lambda:defaultdict(Counter))
        for sid,task,project,records in panel_sessions(panel):
            ident=panel+"/"+sid
            queries=sum(len(r.queries) for r in records)
            rng=random.Random("r83/sql/"+ident)
            orders=list(permutations(names))
            rng.shuffle(orders)
            if not verify:
                timed={name:[] for name in names}
                for order in orders:
                    for name in order:
                        db=database()
                        try:
                            start=time.perf_counter_ns()
                            execute(db,records,name,model)
                            db.commit()
                            elapsed=time.perf_counter_ns()-start
                        finally:
                            db.close()
                        timed[name].append(elapsed)
                meta["rows"][ident]=timed
            for name,blocks in meta["rows"][ident].items():
                rt.require(name in names and len(blocks)==24 and min(blocks)>0,"timing block")
                tasks[task][name].update(requests=queries,us=statistics.median(blocks)/1000)
        result={}
        for name in names:
            vals=[v[name]["us"]/v[name]["requests"] for v in tasks.values() if v[name]["requests"]]
            result[name]=statistics.mean(vals)
        result["contrasts"]={n:compare(tasks,"Partition1",n,"us") for n in names if n!="Partition1"}
        result["zero_query_tasks"]=sum(v[names[0]]["requests"]==0 for v in tasks.values())
        out[panel]=result
        print(panel,result)
    if not verify:
        rt.store("sql_times.json.gz",meta,False)
    rt.store("sql_results.json",out,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--timing",action="store_true")
    args=cli.parse_args()
    (timing if args.timing else study)(args.verify)
