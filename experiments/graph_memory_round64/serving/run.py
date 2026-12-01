"""Measure complete path-to-positive-partner requests on the two frozen retrieval pools."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

HERE = Path(__file__).resolve().parent
DISPATCH = HERE.parent / "dispatch"
sys.path.insert(0,str(DISPATCH))
import sqlite_join as old
from predict import SOURCES, R63, past, read, write

ARMS = ("temp-eager","temp-lazy","json-lazy","json-eager","bind-lazy","temp-batch-lazy")
TABLES = ("anchors","candidates")
IN_JSON = "SELECT f.id FROM json_each(?) j CROSS JOIN file f ON f.name=j.value"
NAMED = ("SELECT f.name,sum(e.n) FROM edge e CROSS JOIN file f ON f.id=e.partner "
         "WHERE e.anchor IN ({}) AND e.partner IN ({}) GROUP BY e.partner")
JSON_QUERY = NAMED.format(IN_JSON,IN_JSON)
NAMED_CANDIDATE = ("SELECT f.name,sum(e.n) FROM anchors a CROSS JOIN candidates c CROSS JOIN edge e "
                   "ON e.anchor=a.id AND e.partner=c.id CROSS JOIN file f ON f.id=e.partner GROUP BY e.partner")
READ_ANCHORS = "SELECT id FROM anchors"
READ_POOL = "SELECT c.id,f.name FROM candidates c JOIN file f ON f.id=c.id"
ALL_COUNTERS = ("steps","statements","rows","param_bytes","json_bytes")


def as_json(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"))


def plan(arm,a,c):
    if arm.startswith("json"):
        return JSON_QUERY,(as_json(a),as_json(c))
    def lookup(xs):
        return "SELECT id FROM file WHERE name IN (" + ",".join("?" for _ in xs) + ")"
    return NAMED.format(lookup(a),lookup(c)),tuple(a)+tuple(c)


def temp_write(table,batch):
    prefix="INSERT OR IGNORE INTO "+table+" "
    return prefix+(IN_JSON if batch else "SELECT id FROM file WHERE name=?")


def prepare(db,arm,shapes):
    """Warm the prepared statement shapes with absent parameter values only."""
    cur=db.cursor()
    if arm.startswith("temp"):
        for t in TABLES:
            cur.execute("CREATE TEMP TABLE "+t+"(id INTEGER PRIMARY KEY)")
        for t in TABLES:
            cur.execute("DELETE FROM "+t)
            batch=arm=="temp-batch-lazy"
            cur.execute(temp_write(t,batch),("[]" if batch else "\x00unseen",)).fetchall()
        for sql in ((NAMED_CANDIDATE,) if arm=="temp-batch-lazy" else (READ_ANCHORS,READ_POOL,old.CANDIDATE)):
            cur.execute(sql).fetchall()
        explain = [NAMED_CANDIDATE if arm=="temp-batch-lazy" else old.CANDIDATE]
        return [r[-1] for r in cur.execute("EXPLAIN QUERY PLAN "+explain[0])]
    examples = [(1,1)] if arm.startswith("json") else sorted(shapes)
    explain = []
    for na,nc in examples:
        sql,args=plan(arm,["\x00unseen"]*na,["\x00unseen"]*nc)
        cur.execute(sql,args).fetchall()
        if not explain:
            explain=[r[-1] for r in cur.execute("EXPLAIN QUERY PLAN "+sql,args)]
    return explain


class Meter:
    def __init__(self,db):
        self.db=db
        self.steps=0
        def step():
            self.steps+=1
            return 0
        db.set_progress_handler(step,1)

    def serve(self,arm,anchors,candidates):
        costs=Counter(dict.fromkeys(ALL_COUNTERS,0))
        phases=defaultdict(Counter)
        def execute(phase,sql,args=(),json_args=False):
            start=self.steps
            rows=self.db.execute(sql,args).fetchall()
            size=sum(len(s.encode("utf-8")) for s in args)
            part=dict(steps=self.steps-start,statements=1,rows=len(rows),param_bytes=size,
                      json_bytes=size if json_args else 0)
            costs.update(part)
            phases[phase].update(part)
            return rows

        if arm.endswith("lazy") and not (anchors and candidates):
            return {},dict(costs),{}
        if not arm.startswith("temp"):
            stmt,values=plan(arm,anchors,candidates)
            rows=execute("select",stmt,values,arm.startswith("json"))
        else:
            for t in TABLES:
                execute("reset","DELETE FROM "+t)
            batch=arm=="temp-batch-lazy"
            for table,paths in zip(TABLES,(anchors,candidates)):
                if batch:
                    execute("load",temp_write(table,True),(as_json(paths),),True)
                else:
                    for p in paths:
                        execute("load",temp_write(table,False),(p,))
            if batch:
                rows=execute("select",NAMED_CANDIDATE)
            else:
                active=execute("map",READ_ANCHORS)
                pool=dict(execute("map",READ_POOL))
                ranks=execute("select",old.CANDIDATE) if active and pool else []
                rows=[(pool[k],v) for k,v in ranks]
        assert len(rows)==len(dict(rows)) and all(isinstance(s,str) and isinstance(v,int) and v>0 for s,v in rows)
        return dict(rows),dict(costs),dict(phases)


def counts(paths,events):
    return dict(Counter(paths[i] for slots in events for _,_,indices in slots for i in indices))


def costs_hash(data):
    return sha256(as_json(sorted(data.items())).encode()).hexdigest()


def synthetic(work):
    dbpath=work/"unit.sqlite"
    old.construct(dbpath,[("mock2",2,["a","b"]),("mock1",3,["a","b","ю'?.py"])])
    tests=[([],["a"],{}),(["a"],[],{}),(["missing"],["b"],{}),(["a"],["missing"],{}),
           (["a","a"],["b","b","ю'?.py"],{"b":2,"ю'?.py":1}),
           (["a","ю'?.py"],["b"],{"b":3})]
    for arm in ARMS:
        with closing(sqlite3.connect(dbpath,cached_statements=512)) as db:
            prepare(db,arm,{(len(a),len(c)) for a,c,_ in tests if a and c})
            meter=Meter(db)
            for a,c,expected in tests:
                actual,charges,_=meter.serve(arm,a,c)
                assert actual==expected and (not arm.endswith("lazy") or bool(charges["steps"])==bool(a and c))
    return len(tests)*len(ARMS)


def run():
    in_files = {t:DISPATCH/(t+"-inputs.json.gz") for t in SOURCES}
    grouped=defaultdict(list)
    for tag,file in in_files.items():
        data=read(file)
        assert len(data)==345
        for q,row in data.items():
            a=row["anchors"]
            c=[p for p in row["paths"] if p not in a]
            grouped[row["base"]].append((tag,q,a,c,counts(row["paths"],row["events"])))
    histories=past.archived_history()
    more=R63/"dense_transfer"/"extra-history.json.gz"
    histories.update(read(more))
    fingerprints=[*in_files.values(),past.R55/"history.json.gz",past.R56/"histories.json.gz",more,
                  DISPATCH/"sqlite_join.py",HERE/"PROTOCOL_RU.md"]
    logs={tag:{} for tag in SOURCES}
    plans=defaultdict(dict)
    shape_sums=Counter()
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".cases-") as temp:
        tmp=Path(temp)
        edge_tests=synthetic(tmp)
        for base,cases in sorted(grouped.items()):
            file=tmp/"snapshot.sqlite"
            history=histories.get(base,{}).get("history",[])
            assert history or all(not a for _,_,a,_,_ in cases)
            shape_sums.update(old.construct(file,history))
            shapes={(len(a),len(c)) for _,_,a,c,_ in cases if a and c}
            for arm in ARMS:
                with closing(sqlite3.connect(file,cached_statements=512)) as db:
                    explain=prepare(db,arm,shapes)
                    ph=sha256(as_json(explain).encode()).hexdigest()[:16]
                    record=plans[arm].setdefault(ph,{"plan":explain,"bases":0})
                    record["bases"]+=1
                    meter=Meter(db)
                    for tag,q,a,c,expected in cases:
                        actual,cost,phases=meter.serve(arm,a,c)
                        assert actual==expected,(base,tag,q,arm,actual,expected)
                        trial=logs[tag].setdefault(q,dict(base=base,anchor_count=len(a),eligible_count=len(c),
                                      positive=len(expected),weight=sum(expected.values()),out_hash=costs_hash(expected),
                                      arms={}))
                        trial["arms"][arm]=dict(total=cost,phases=phases)
            file.unlink()
    return dict(sqlite=sqlite3.sqlite_version,warm_statements=True,plans=plans,pools=logs,n_bases=len(grouped),
                files={p.relative_to(HERE.parents[1]).as_posix():sha256(p.read_bytes()).hexdigest() for p in fingerprints},
                construction=shape_sums,synthetic_cases=edge_tests)


def agg(group,arm):
    total=Counter(dict.fromkeys(ALL_COUNTERS,0))
    phases=defaultdict(Counter)
    count=0
    for q,row in group:
        count+=1
        total.update(row["arms"][arm]["total"])
        for k,v in row["arms"][arm]["phases"].items():
            phases[k].update(v)
    return dict(n=count,total=total,phases=phases)


def summarize(raw):
    pools={}
    old_result=read(DISPATCH/"sql-results.json")
    for tag,queries in raw["pools"].items():
        cases=queries.items()
        groups={"all":cases,"empty_input":[x for x in cases if not (x[1]["anchor_count"] and x[1]["eligible_count"])],
                "nonempty_no_evidence":[x for x in cases if x[1]["anchor_count"] and x[1]["eligible_count"] and not x[1]["positive"]],
                "positive":[x for x in cases if x[1]["positive"]]}
        assert sum(len(groups[k]) for k in ("empty_input","nonempty_no_evidence","positive"))==len(cases)
        by_group={k:{arm:agg(rows,arm) for arm in ARMS} for k,rows in groups.items()}
        paired={}
        for arm in ARMS:
            diffs=[r["arms"]["temp-lazy"]["total"]["steps"]-r["arms"][arm]["total"]["steps"] for r in queries.values()]
            paired[arm]=dict(fewer=sum(d>0 for d in diffs),equal=diffs.count(0),more=sum(d<0 for d in diffs),
                             net_saved=sum(diffs),worst=min(diffs),best=max(diffs))
        prior=old_result["pools"][tag]["arms"]["candidate"]["with_setup"]
        pools[tag]=dict(n=len(queries),weights=sum(r["weight"] for r in queries.values()),
                        positives=sum(r["positive"] for r in queries.values()),groups=by_group,
                        original_published=prior,original_warm_difference=by_group["all"]["temp-eager"]["total"]["steps"]-prior,
                        paired_vs_temp_lazy=paired)
    return dict(sqlite=raw["sqlite"],n_bases=raw["n_bases"],synthetic_cases=raw["synthetic_cases"],pools=pools)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    raw=run()
    stats=summarize(raw)
    for n,obj in (("calls.json.gz",raw),("results.json",stats)):
        if args.verify:
            assert read(HERE/n)==obj,n
        else:
            write(HERE/n,obj)
    print("SQLite",raw["sqlite"],"snapshots",raw["n_bases"],"all named outputs match")
    for pool,v in stats["pools"].items():
        print(pool,{a:ss["total"]["steps"] for a,ss in v["groups"]["all"].items()})
