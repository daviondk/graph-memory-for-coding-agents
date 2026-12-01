"""Meter the SQLite instruction stream for the two pushed-down lookup implementations."""
import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import tempfile

from physical import HERE, PATHS, independent_scores, initial, open_connection, read, read_graph, write, write_event


class BufferedRows(list):
    def fetchone(self):
        return self[0] if self else None


class Meter:
    def __init__(self,db):
        self.db=db
        self.counters=Counter()
        self.plan=None

    def create_function(self,*args,**kwargs):
        self.db.create_function(*args,**kwargs)

    def execute(self,sql,params=()):
        if "json_each" not in sql:
            return self.db.execute(sql,params)
        if self.plan is None:
            self.plan=list(self.db.execute("EXPLAIN QUERY PLAN "+sql,params))
        n=0
        def step():
            nonlocal n
            n+=1
            return 0
        self.db.set_progress_handler(step,1)
        try:
            rows=BufferedRows(self.db.execute(sql,params))
        finally:
            self.db.set_progress_handler(None,0)
        self.counters["sqlite_vm_steps"]+=n
        self.counters["calls"]+=1
        return rows


def capture():
    prev=read(HERE/"fresh-operations.json.gz")["runs"]
    cases={}
    for repo,stream in read(PATHS["fresh"]).items():
        queries={row["step"]:row for row in independent_scores(stream)["rows"]}
        with tempfile.TemporaryDirectory(dir=HERE,prefix=".vm-") as tmp:
            for index,mode in enumerate(("dense_join","split_join")):
                path=Path(tmp)/f"{index}.sqlite"
                initial(path)
                catalog={}
                calls=[]
                with closing(open_connection(path)) as db:
                    meter=Meter(db)
                    for t,(_,raw) in enumerate(stream):
                        if t in queries:
                            anchor=catalog.get(queries[t]["anchor"],-1)
                            prior=meter.counters["sqlite_vm_steps"]
                            rank,cost=read_graph(meter,anchor,mode)
                            ref=prev["fresh/"+repo][mode]["rows"][t]
                            assert (rank,cost)==(ref["rank"],ref["read"])
                            calls.append([t,meter.counters["sqlite_vm_steps"]-prior,cost.get("udf_input_bytes",0)])
                        with db:
                            write_event(db,catalog,t,raw if len(raw)<=64 else [],mode)
                cases[repo+"/"+mode]=dict(queries=calls,plan=meter.plan,totals=dict(meter.counters))
    return dict(cases=cases,sqlite_version=__import__("sqlite3").sqlite_version)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    evidence=capture()
    file=HERE/"vm-results.json"
    if args.verify:
        assert read(file)==__import__("json").loads(__import__("json").dumps(evidence))
    else:
        write(file,evidence)
    for mode in ("dense_join","split_join"):
        cases=[v for k,v in evidence["cases"].items() if k.endswith("/"+mode)]
        print(mode,sum(v["totals"]["sqlite_vm_steps"] for v in cases),"VDBE operations")
