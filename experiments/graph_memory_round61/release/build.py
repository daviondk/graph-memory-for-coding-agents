"""Derive demo data from live reader state; build and validate the portable ZIP."""
import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"frontier_cache"))
from inspect_query import inspect
from run_cache import R60, prepare, load
from replay import respond


def build(root):
    engine = "python-poetry/tomlkit"
    stream = load(R60/"panel/events.json.gz")[engine]
    ops,_ = prepare(stream,"B")
    states = [inspect(engine,m,1024,include_state=True) for m in ("local","local_tie","bound")]
    (root/"client.json").write_text(json.dumps(states,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    with closing(sqlite3.connect(root/"examples.sqlite")) as db:
        db.execute("""CREATE TABLE incidence (example INTEGER, event INTEGER, member INTEGER,
                      PRIMARY KEY (example,event,member)) WITHOUT ROWID""")
        for which,state in enumerate(states,1):
            rows = ((which,op[1],f) for op in ops if op[0]=="w" and op[1]<state["append_prefix"]
                    and state["anchor"] in op[3] for f in op[3] if f!=state["anchor"])
            db.executemany("INSERT INTO incidence VALUES (?,?,?)",rows)
        db.commit()
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
    members = {n:(root/n).read_bytes() for n in ("examples.sqlite","client.json")}
    for n in ("demo.html","demo-en.html"):
        members[n]=(HERE.parent/"frontier_cache"/n).read_bytes()
    members["replay.py"]=(HERE/"replay.py").read_bytes().replace(b"\r\n",b"\n")
    note=(HERE/"README.md").read_text(encoding="utf-8").replace("Download and extract [the portable demonstration](candidate.zip). ","")
    note=note.split("[Recorded examples]")[0]+"Full results: https://github.com/daviondk/graph-memory-for-coding-agents/tree/research/graph-memory-round20/experiments/graph_memory_round61\n"
    members["README.md"]=note.encode()
    with zipfile.ZipFile(root/"candidate.zip","w") as archive:
        for name, blob in sorted(members.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,blob)
    return dict(members={name:sha256(val).hexdigest() for name,val in sorted(members.items())},
                interventions=69,format="SQLite incidence projections plus Python standard-library client")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    with TemporaryDirectory(dir=HERE) as name:
        tmp=Path(name)
        proof=build(tmp)
        for file in ("client.json","examples.sqlite","candidate.zip"):
            if args.verify:
                assert (HERE/file).read_bytes()==(tmp/file).read_bytes(),file
            else:
                (HERE/file).write_bytes((tmp/file).read_bytes())
        checks=0
        for which in (1,2,3):
            values=[None] if which==1 else [None,*range(33)]
            for value in values:
                respond(which,value,verify=True)
                checks+=1
        assert checks==proof["interventions"]
        assert respond(2)["graph_queries_during_decision"]==0 and respond(2,3)["graph_queries_during_decision"]==1
        assert respond(3)["graph_queries_during_decision"]==1 and respond(3,0)["graph_queries_during_decision"]==0
        out=HERE/"verification.json"
        if args.verify:
            assert proof==json.loads(out.read_bytes())
        else:
            out.write_text(json.dumps(proof,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print("Verified",checks,"decisions against SQLite.")
if __name__=="__main__":
    main()
