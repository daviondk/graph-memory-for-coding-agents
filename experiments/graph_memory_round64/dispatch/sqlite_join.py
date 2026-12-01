"""Run alternative exact membership joins against complete, historical SQLite adjacency lists."""
import argparse
from collections import Counter, defaultdict, deque
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

from predict import HERE, R63, SOURCES, past, read, write

FULL = "SELECT e.partner,sum(e.n) FROM anchors a CROSS JOIN edge e ON e.anchor=a.id GROUP BY e.partner"
CANDIDATE = ("SELECT e.partner,sum(e.n) FROM anchors a CROSS JOIN candidates c CROSS JOIN edge e "
             "ON e.anchor=a.id AND e.partner=c.id GROUP BY e.partner")
ADJACENCY = ("SELECT e.partner,sum(e.n) FROM anchors a CROSS JOIN edge e ON e.anchor=a.id "
             "CROSS JOIN candidates c ON c.id=e.partner GROUP BY e.partner")
PLANNER = ("SELECT e.partner,sum(e.n) FROM anchors a JOIN edge e ON e.anchor=a.id "
           "JOIN candidates c ON c.id=e.partner GROUP BY e.partner")
PROBE = ("SELECT 1 FROM anchors a CROSS JOIN candidates c CROSS JOIN edge e "
         "ON e.anchor=a.id AND e.partner=c.id LIMIT 1")
DEGREE = "SELECT sum(d.n) FROM anchors a CROSS JOIN degree d ON d.anchor=a.id"
QUERIES={"full":FULL,"candidate":CANDIDATE,"adjacency":ADJACENCY,"planner":PLANNER,
         "probe":PROBE,"degree":DEGREE,
         "two_in":("SELECT partner,sum(n) FROM edge WHERE anchor IN (SELECT id FROM anchors) "
                   "AND partner IN (SELECT id FROM candidates) GROUP BY partner"),
         "join_in":("SELECT e.partner,sum(e.n) FROM anchors a CROSS JOIN edge e ON e.anchor=a.id "
                    "WHERE e.partner IN (SELECT id FROM candidates) GROUP BY e.partner")}
ARMS=("full","candidate","adjacency","planner","exists_first","degree_switch","two_in","join_in")


def construct(file,history):
    windows=defaultdict(lambda:deque(maxlen=8))
    # Source lists newest event first. Deques below advance in true chronological order.
    names=set()
    for _,size,paths in reversed(history):
        if 2<=size<=20:
            assert len(paths)==len(set(paths))==size
            names.update(paths)
            for anchor in paths:
                windows[anchor].append(paths)
    catalog={p:i for i,p in enumerate(sorted(names))}
    with closing(sqlite3.connect(file)) as db:
        db.execute("PRAGMA page_size=4096")
        db.executescript("""
        CREATE TABLE file(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL);
        CREATE TABLE edge(anchor INTEGER, partner INTEGER, n INTEGER NOT NULL,
                          PRIMARY KEY(anchor,partner)) WITHOUT ROWID;
        CREATE TABLE degree(anchor INTEGER PRIMARY KEY,n INTEGER NOT NULL);
        """)
        db.executemany("INSERT INTO file VALUES(?,?)",[(i,p) for p,i in catalog.items()])
        n_edges=0
        for anchor,events in windows.items():
            counts=Counter(p for paths in events for p in paths if p!=anchor)
            db.executemany("INSERT INTO edge VALUES(?,?,?)",
                           [(catalog[anchor],catalog[p],n) for p,n in counts.items()])
            db.execute("INSERT INTO degree VALUES(?,?)",(catalog[anchor],len(counts)))
            n_edges+=len(counts)
        db.execute("ANALYZE")
        db.commit()
    return dict(files=len(names),edges=n_edges,degree_rows=len(windows),bytes=file.stat().st_size)


class Meter:
    def __init__(self,db):
        self.db=db
        self.steps=0
        def step():
            self.steps+=1
            return 0
        db.set_progress_handler(step,1)

    def query(self,sql,params=()):
        before=self.steps
        rows=self.db.execute(sql,params).fetchall()
        return rows,dict(steps=self.steps-before,rows=len(rows),statements=1)


def experiment(meter,row):
    common=Counter()
    def setup(sql,args=()):
        rows,cost=meter.query(sql,args)
        common.update(cost)
        return rows
    setup("DELETE FROM anchors")
    setup("DELETE FROM candidates")
    eligible=[p for p in row["paths"] if p not in row["anchors"]]
    # The SQL catalog lookup for every input is included in shared setup.
    for table,paths in (("anchors",row["anchors"]),("candidates",eligible)):
        for path in paths:
            setup("INSERT OR IGNORE INTO "+table+" SELECT id FROM file WHERE name=?",(path,))
    active=setup("SELECT id FROM anchors")
    pool_sql=setup("SELECT c.id,f.name FROM candidates c JOIN file f ON f.id=c.id")
    pool=dict(pool_sql)
    expected=Counter(row["paths"][i] for slots in row["events"] for _,_,indices in slots for i in indices)
    arms={}
    for arm in ARMS:
        receipt=Counter()
        def issue(kind):
            rows,cost=meter.query(QUERIES[kind])
            receipt.update(cost)
            receipt["called_"+kind]+=1
            receipt["steps_"+kind]+=cost["steps"]
            return rows
        ans=[]
        if active and pool:
            if arm=="exists_first":
                if issue("probe"):
                    ans=issue("candidate")
            elif arm=="degree_switch":
                degree=issue("degree")[0][0]
                ans=issue("adjacency" if degree<=len(active)*len(pool) else "candidate")
            else:
                ans=issue(arm)
        returned={pool[k]:n for k,n in ans if k in pool}
        assert returned==expected
        receipt["evidence_rows"]=len(ans)
        arms[arm]=dict(receipt)
    return dict(setup=dict(common),anchors=len(active),candidates=len(pool),
                correct_positive_counts=len(expected),arms=arms)


def run(warm):
    histories=past.archived_history()
    histories.update(read(R63/"dense_transfer"/"extra-history.json.gz"))
    cases=defaultdict(list)
    for tag in SOURCES:
        for q,row in read(HERE/(tag+"-inputs.json.gz")).items():
            cases[row["base"]].append((tag,q,row))
    runs={tag:{} for tag in SOURCES}
    construction={}
    plans={}
    for base,items in sorted(cases.items()):
        with tempfile.TemporaryDirectory(dir=HERE,prefix=".snapshot-") as directory:
            file=Path(directory)/"index.sqlite"
            # For queries without a structured anchor no history service is called.
            # A base may nevertheless carry a different query with an anchor.
            source=histories[base]["history"] if base in histories else []
            assert source or all(not row["anchors"] for _,_,row in items)
            construction[base]=construct(file,source)
            construction[base]["history_available"]=bool(source)
            with closing(sqlite3.connect(file, cached_statements=128)) as db:
                db.executescript("""
                CREATE TEMP TABLE anchors(id INTEGER PRIMARY KEY);
                CREATE TEMP TABLE candidates(id INTEGER PRIMARY KEY);
                """)
                details={k:[r[-1] for r in db.execute("EXPLAIN QUERY PLAN "+sql)] for k,sql in QUERIES.items()}
                if warm:
                    for statement in QUERIES.values():
                        db.execute(statement).fetchall()
                meter=Meter(db)
                for tag,q,row in items:
                    runs[tag][q]=experiment(meter,row)
                plans[base]=details
    return dict(runs=runs,construction=construction,plans=plans,sqlite=sqlite3.sqlite_version,warm_statements=warm)


def aggregate(raw):
    summary={}
    for tag,queries in raw["runs"].items():
        result={}
        for arm in ARMS:
            total=Counter()
            for row in queries.values():
                cost=row["arms"][arm]
                total.update(cost)
                total["setup_steps"]+=row["setup"]["steps"]
                total["with_setup"]+=row["setup"]["steps"]+cost.get("steps",0)
            result[arm]=dict(total)
        oracle=sum(min(row["arms"]["candidate"].get("steps",0),row["arms"]["adjacency"].get("steps",0))
                   for row in queries.values())
        probes=result["exists_first"].get("steps_probe",0)
        avoided=sum(r["arms"]["candidate"].get("steps",0) for r in queries.values() if not r["correct_positive_counts"])
        excess=result["exists_first"]["steps"]-result["candidate"]["steps"]
        repeated=sum(r["arms"]["exists_first"].get("steps_candidate",0)-r["arms"]["candidate"].get("steps",0)
                     for r in queries.values() if r["correct_positive_counts"])
        assert excess==probes-avoided+repeated
        summary[tag]=dict(n=len(queries),arms=result,oracle_two=oracle,
            probe_decomposition=dict(probes=probes,avoided_scoring=avoided,repeat_scoring_difference=repeated,excess=excess),
            counts_verified=sum(row["correct_positive_counts"] for row in queries.values()),
            n_with_positive=sum(row["correct_positive_counts"]>0 for row in queries.values()))
    return dict(pools=summary,snapshots=len(raw["construction"]),
                populated_snapshots=sum(x["history_available"] for x in raw["construction"].values()),
                construction=dict(sum((Counter({k:v for k,v in x.items() if k!="history_available"})
                                       for x in raw["construction"].values()),Counter())))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--rerun",action="store_true")
    cli.add_argument("--cold",action="store_true",help="Include the first preparation of each instrumented statement per snapshot.")
    a=cli.parse_args()
    prefix="sql-cold" if a.cold else "sql"
    file=HERE/(prefix+"-operations.json.gz")
    if a.verify:
        raw=read(file)
        if a.rerun:
            assert run(not a.cold)==raw
    else:
        raw=run(not a.cold)
        write(file,raw)
    result=aggregate(raw)
    if a.verify:
        assert result==read(HERE/(prefix+"-results.json"))
    else:
        write(HERE/(prefix+"-results.json"),result)
    for tag,g in result["pools"].items():
        print(tag,{name:(v.get("steps",0),v["evidence_rows"]) for name,v in g["arms"].items()},g["oracle_two"])
    print(result["construction"])
