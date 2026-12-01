"""Passive per-read SQL byte meter and exact-incidence oracle for controls and primary pairs."""
from collections import Counter, defaultdict
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from review import EXP, HERE, R61, read, source

sys.path.insert(0,str(R61/"faults"))
from fault_reader import FaultReader, split, update
from run_coverage import BlockStore, Hot, prepare, possible_losses
from summary_cache import SketchPolicy, XOR
spec=spec_from_file_location("reviewed_strong",R61/"transfer/evaluate.py")
tr=module_from_spec(spec)
spec.loader.exec_module(tr)


class Result:
    def __init__(self, rows):
        self.rows=rows
    def fetchone(self):
        return next(iter(self.rows), None)
    def fetchall(self):
        return self.rows


class SQLiteMeter:
    def __init__(self, connection):
        self.connection=connection
        self.n=[0,0,0,0]

    def execute(self, sql, args):
        rows=self.connection.execute(sql,args).fetchall()
        if sql.startswith("SELECT js FROM posting "):
            col=0
        elif sql.startswith("SELECT members FROM event "):
            col=1
        else:
            raise AssertionError(sql)
        self.n[col]+=sum(len(r[0]) for r in rows)
        self.n[col+2]+=1
        return Result(rows)


def wrap_reader(reader):
    original=reader.admit
    def admit(f,ids,record,stats):
        assert tuple(ids)==reader.external
        reader.confirmed=True
        return original(f,ids,record,stats)
    reader.admit=admit
    if isinstance(reader,FaultReader):
        recover=reader.recover
        def exact_fields(record,present):
            fields,exceptions=split(record,reader.width,reader.decode_list)
            expected=[0]*reader.width
            for j in reader.external:
                update(expected,j)
            assert expected==fields
            assert set(present).union(exceptions)<=set(reader.external)
            reader.subsets+=1
            return recover(record,present)
        reader.recover=exact_fields
    reader.subsets=0
    return reader


def case(db_path,branch,group,layout,repo,old):
    ops,_=prepare(source(group)[repo],layout)
    total=sum(o[0]=="w" for o in ops)
    cap=1024
    readers={}
    idx=0
    gold=defaultdict(list)
    totals=Counter()
    with closing(BlockStore(db_path,"filelist",True)) as db:
        for op in ops:
            if not readers and db.next_id==total//2:
                hot=Hot()
                ctor=tr.StrongSketch if branch=="transfer" else SketchPolicy
                for name,kind in (("exact",None),("xor",XOR)):
                    readers[f"{cap}/{name}"]=wrap_reader(
                        ctor(db,hot,cap,kind) if branch=="transfer" else ctor(db,hot,kind,cap))
                if branch=="transfer":
                    seeds=["clean"] if group=="r60" else list(map(str,range(5)))
                else:
                    seeds=["half"]
                for seed in seeds:
                    if seed=="clean":
                        lost=set()
                    else:
                        prefix="R61" if branch=="faults" else seed
                        import hashlib
                        lost={j for j in range(total) if hashlib.sha256(f"{prefix}/{repo}/{j}".encode()).digest()[0]<128}
                    for name in ("count","hybrid"):
                        cls=tr.StrongHybrid if branch=="transfer" else FaultReader
                        readers[f"{cap}/{seed}/{name}"]=wrap_reader(cls(db,hot,cap,name,lost))
            if op[0]=="w":
                _,j,sha,files=op
                assert db.append(j,sha,files)
                for f in files:
                    gold[f].append(j)
                if readers:
                    before=possible_losses(hot,files)
                    hot.append(j,files)
                    lost=[(key,before[key]) for key in sorted(before) if key not in hot.live]
                    for r in readers.values():
                        if isinstance(r,FaultReader):r.after_committed(j,files,lost)
                        else:r.after_write(j,files)
            elif readers:
                _,f,tie,prior,expected=op
                for label,r in readers.items():
                    r.external=tuple(gold[f])
                    hot_fast=f in r.known and f not in hot.lost_shared
                    if hot_fast:
                        assert set(hot.incident.get(f,()))==set(r.external)
                    r.confirmed=False
                    backend=db.db
                    meter=SQLiteMeter(backend)
                    db.db=meter
                    try:
                        rank,stats=r.read(f,tie,prior)
                    finally:
                        db.db=backend
                    assert r.confirmed or hot_fast
                    assert rank==expected
                    assert meter.n==old[idx]["arms"][label][:4]
                    totals["sqlite_bytes"]+=sum(meter.n[:2])
                    totals["sql_calls"]+=sum(meter.n[2:])
                    totals["exact_list_checks"]+=1
                idx+=1
    assert idx==len(old)
    totals["subset_and_field_checks"]=sum(r.subsets for r in readers.values())
    return dict(totals)


def main():
    report={}
    with TemporaryDirectory(dir=HERE) as tmp:
        db=Path(tmp)/"source.sqlite"
        for branch in ("faults","transfer"):
            raw=read(R61/branch/"runs.json.gz")
            for key,entry in raw["cases"].items():
                if branch=="faults":
                    group,layout,repo=key.split("/",2)
                else:
                    group,repo=key.split("/",1)
                    group="r60" if group=="calibration" else group
                    layout="B"
                report[branch+"/"+key]=case(db,branch,group,layout,repo,entry["logs"])
                db.unlink()
    path=HERE/"meter.json"
    if "--verify" in sys.argv:
        assert json.loads(path.read_bytes())==report
    else:
        path.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(dict(sum((Counter(v) for v in report.values()),Counter())))


if __name__=="__main__":
    main()
