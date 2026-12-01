"""Paired warm/cold address recovery with a strong growing cache on both clients."""
import argparse
from bisect import bisect_left
from collections import Counter
from contextlib import closing
import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"resume"))
from audit import independently_schedule
from run_resume import (BEST, PANELS, build, control, digest, fetch, inputs, pack_state,
                        persist, u, unpack_list, varints, write_json)

CAPS=(0,1,2,4,8)
HORIZONS=(1,4,16,"all")


def handle(db, cache, f, t, expected):
    if f<0:
        assert not expected
        return [0,0,-1]
    if f not in cache:
        body=BEST(fetch(db,f,t))
        cached=unpack_list(body)
        cost=control(body,b"F"+u(f),b"F")
        old_size=-1
    else:
        old=cache[f]
        first_possible=old[-1]+1 if old else 0
        delta=fetch(db,f,t,first_possible)
        body=BEST(tuple(x-first_possible for x in delta)) if delta else b""
        new=tuple(x+first_possible for x in unpack_list(body)) if body else ()
        cached=old+new
        cost=control(body,b"D"+u(f,first_possible),b"D" if delta else b"S")
        old_size=len(old)
    assert cached==expected
    cache[f]=cached
    return [*cost,old_size]


def one_case(items, db_path, checkpoint_path):
    events,queries=independently_schedule(items)
    positions=[t for t,_ in queries]
    samples=[]
    with closing(build(db_path,events)) as db:
        gold=[tuple(j for j,files in enumerate(events[:t]) if f in files) for t,f in queries]
        for cut in range(len(events)//2,len(events),8):
            resume=bisect_left(positions,cut+16)
            if resume==len(queries):
                continue
            keys=[]
            for t,f in reversed(queries[:bisect_left(positions,cut)]):
                if f>=0 and f not in keys:
                    keys.append(f)
                if len(keys)==max(CAPS):
                    break
            caches={}
            prices={}
            for cap in CAPS:
                if cap==0:
                    caches[cap]={}
                    prices[cap]=[0,0]
                    continue
                chosen=keys[:cap]
                snapshot={f:tuple(j for j,files in enumerate(events[:cut]) if f in files)
                          for f in reversed(chosen)}
                (frozen,reopened),price=persist(checkpoint_path,pack_state(cut,snapshot))
                assert frozen==cut and reopened==snapshot
                caches[cap]=reopened
                prices[cap]=[price["write_bytes"],price["read_bytes"]]
            reads=[]
            visited=set()
            for i in range(resume,len(queries)):
                t,f=queries[i]
                arms={}
                for cap in CAPS:
                    arms[cap]=handle(db,caches[cap],f,t,gold[i])
                    if f in visited or f not in keys[:cap]:
                        assert arms[cap]==arms[0]
                reads.append([t,f,len(gold[i]),digest(varints(gold[i])),arms])
                visited.add(f)
            samples.append(dict(cut=cut,resume_index=resume,retained_mru=keys,prices=prices,reads=reads))
    return samples


def aggregate(cases):
    groups={}
    for panel in [*PANELS,"all"]:
        selected={k:s for k,s in cases.items() if panel=="all" or k.startswith(panel+"/")}
        for h in HORIZONS:
            horizon=str(h)
            label=f"{panel}/{horizon}"
            group={}
            for capint in CAPS:
                cap=str(capint)
                tot=Counter()
                projects={}
                for name,windows in selected.items():
                    project=Counter()
                    for w in windows:
                        rows=w["reads"]
                        if h!="all":
                            if len(rows)<h:
                                continue
                            rows=rows[:h]
                        write,read=w["prices"][cap]
                        charges=write+read
                        cold=sum(r[4]["0"][0] for r in rows)
                        ram=sum(r[4][cap][0] for r in rows)
                        durable=ram+charges
                        project.update(dict(windows=1,requests=len(rows),cold=cold,ram=ram,
                                            durable=durable,write=write,read=read,
                                            durable_wins=int(durable<cold),durable_ties=int(durable==cold),
                                            ram_wins=int(ram<cold),ram_ties=int(ram==cold)))
                        if capint and h=="all":
                            cumulative=0
                            first=None
                            for q,r in enumerate(rows,1):
                                cumulative+=r[4]["0"][0]-r[4][cap][0]
                                if cumulative>=charges and first is None:
                                    first=q
                            project["ever_break_even"]+=int(first is not None)
                    if project:
                        projects[name]=dict(project)
                        tot.update(project)
                group[cap]=dict(total=dict(tot),projects=projects)
            groups[label]=group
    return groups


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    archive=HERE/"runs.json.gz"
    metadata=dict(protocol_sha256=digest((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")),
                  inputs=inputs(), format="r61-resume-horizon-1")
    if not args.verify:
        cases={}
        with TemporaryDirectory(dir=HERE) as tmp:
            root=Path(tmp)
            for panel,frozen in PANELS.items():
                streams=json.loads(gzip.decompress(frozen.read_bytes()))
                for name,items in streams.items():
                    db_path=root/"graph.sqlite"
                    checkpoint=root/"state.sqlite"
                    cases[panel+"/"+name]=one_case(items,db_path,checkpoint)
                    db_path.unlink()
                    if checkpoint.exists():
                        checkpoint.unlink()
                    print(panel,name,len(cases[panel+"/"+name]),flush=True)
        write_json(archive,dict(cases=cases,**metadata))
    raw=json.loads(gzip.decompress(archive.read_bytes()))
    assert all(raw[k]==v for k,v in metadata.items())
    old=json.loads(gzip.decompress((HERE.parent/"resume/runs.json.gz").read_bytes()))["cases"]
    for name,windows in raw["cases"].items():
        one=[r for r in old[name] if r["pause"]==16]
        assert len(windows)==len(one)
        for w,r in zip(windows,one):
            t,f,_,checksum,arms=w["reads"][0]
            assert (w["cut"],t,f,checksum)==(r["cut"],r["target"],r["anchor"],r["sha256_P"])
            assert arms["0"][:2]==r["cost"]["full"] and arms["8"][:2]==r["cost"]["delta"]
            assert w["prices"]["8"]==[r["write_bytes"],r["read_bytes"]]
    result=aggregate(raw["cases"])
    if args.verify:
        assert result==json.loads((HERE/"results.json").read_bytes())
        print("Verified raw horizons, all per-project sums, and independent H=1 endpoints")
    else:
        write_json(HERE/"results.json",result)


if __name__=="__main__":
    main()
