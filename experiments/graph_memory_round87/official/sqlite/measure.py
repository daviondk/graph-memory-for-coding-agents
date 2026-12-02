"""Replay a fixed sequence of insertions, replacements, retractions and retries on real SQLite."""
import argparse
from hashlib import sha256
from pathlib import Path
import sqlite3
import sys
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from archive import Archive, exhaustive
from evaluate import R56, SOURCES, read, store
from store import Store


MODES = ("group","probe","incremental")
STAGES = ("insert4b","insert8b","insert_lex","insert_repomap","replace4b","restore4b","retract8b","restore8b","retry8b")


def independent(rows):
    by_file = {}
    scores = {}
    from fractions import Fraction
    for row in rows:
        for i,f in enumerate(row,1):
            by_file.setdefault(f,[]).append(i)
            scores[f] = scores.get(f,Fraction(0)) + Fraction(1,60+i)
    stats = {f:(len(ranks),min(ranks)) for f,ranks in by_file.items()}
    ranked = sorted(scores,key=lambda f:(-scores[f],f))[:5]
    return stats,ranked


def check_state(db, rows):
    expected,ranking = independent(rows)
    assert db.group()==expected
    if db.mode=="incremental":
        live={f:(n,r) for f,n,r in db.rows("SELECT file,degree,first FROM file_stat")}
        assert live==expected
    arc=Archive(rows)
    assert db.profile(expected)==arc.tail
    return ranking,arc


def assess(db, rows):
    ranking,arc=check_state(db,rows)
    (answer,packets,entries),read_cost=db.measured(db.query,arc.lengths)
    assert answer==ranking==exhaustive(rows)[:5]
    ref=list(arc.packets("count_tail",2))
    assert packets==ref[:len(packets)]
    return dict(cost=read_cost,rank=answer,entries=entries,rounds=len(packets)-1,
                payload=sum(map(len,packets)),sha256=sha256(b"".join(packets)).hexdigest())


def check_corner_cases():
    # A short transaction, a within-list reorder, duplicate sources, rollback at commit,
    # withdrawal of all sources and restore. The oracle reads only the confirmed Python state.
    expected=[[],[],[],[]]
    seq=[(0,[4,3,2,1,0]),(0,[0,1,2,3,4]),(1,[0,1,2,3,4]),(0,[]),(1,[]),(3,[1])]
    states=0
    for mode in MODES:
        db=Store(mode)
        try:
            db.setup()
            expected=[[],[],[],[]]
            assess(db,expected)
            for s,row in seq:
                prior=assess(db,expected)
                try:
                    db.update(s,row,interrupt=True)
                except RuntimeError as err:
                    assert str(err)=="interrupted test transaction"
                else:
                    raise AssertionError("an injected failure committed")
                after=assess(db,expected)
                assert all(prior[k]==after[k] for k in ("rank","payload","sha256","entries","rounds"))
                db.update(s,row)
                expected[s]=row
                assess(db,expected)
                states+=1
        finally:
            db.db.close()
    return dict(rollback_states=states,empty_and_reorders=True)


def run():
    ranks=read(R56/"publisher.json.gz")
    roster=read(R56/"roster.json")
    catalog=read(R56/"catalog.json.gz")
    outputs={}
    for q,r in sorted(roster.items()):
        if not r["eligible"]:
            continue
        paths=catalog[r["base"]]
        index={p:i for i,p in enumerate(paths)}
        assert len(paths)<=65536
        lists=[[index[p] for p in ranks[q][s]] for s in SOURCES]
        seq=list(enumerate(lists))+[(0,lists[3]),(0,lists[0]),(1,[]),(1,lists[1]),(1,lists[1])]
        runs={}
        for mode in MODES:
            db=Store(mode)
            try:
                _,setup=db.measured(db.setup)
                log=[]
                rows=[[],[],[],[]]
                for stage,(source,row) in zip(STAGES,seq,strict=True):
                    changes,writes=db.measured(db.update,source,row)
                    rows[source]=row
                    result=assess(db,rows)
                    log.append(dict(stage=stage,update=writes,changes=changes,read=result.pop("cost"),
                                    result=result,storage=db.storage()))
                runs[mode]=dict(setup=setup,events=log)
            finally:
                db.db.close()
        for i in range(len(seq)):
            outputs_i=[runs[mode]["events"][i]["result"] for mode in MODES]
            assert outputs_i[0]==outputs_i[1]==outputs_i[2]
        assert runs["group"]["events"][3]["result"]==runs["group"]["events"][-1]["result"]
        outputs[q]=dict(repo=r["repo"],plans=runs)
    return outputs


def aggregate(rows):
    totals={}
    stage_sums={}
    for mode in MODES:
        events=[e for r in rows.values() for e in r["plans"][mode]["events"]]
        def summarize(events):
            return {phase:{k:sum(e[phase][k] for e in events) for k in ("vm","statements","returned","changed")}
                    for phase in ("update","read")}
        totals[mode]=summarize(events)
        totals[mode]["setup"]={k:sum(r["plans"][mode]["setup"][k] for r in rows.values())
                               for k in ("vm","statements","returned","changed")}
        stage_sums[mode]={stage:summarize([e for e in events if e["stage"]==stage]) for stage in STAGES}
        totals[mode]["payload"]=sum(e["result"]["payload"] for e in events)
        totals[mode]["entries"]=sum(e["result"]["entries"] for e in events)
        totals[mode]["rounds"]=sum(e["result"]["rounds"] for e in events)
        totals[mode]["final_storage"]={k:sum(r["plans"][mode]["events"][-1]["storage"][k] for r in rows.values())
                                       for k in ("bytes","pages","free")}
        totals[mode]["highwater_bytes"]=sum(max(e["storage"]["bytes"] for e in r["plans"][mode]["events"]) for r in rows.values())
    projects=sorted({r["repo"] for r in rows.values()})
    ix=[projects.index(r["repo"]) for r in rows.values()]
    draws=np.random.default_rng(870115).integers(len(projects),size=(10000,len(projects)))
    counts=np.bincount(ix)[draws].sum(1)
    pairs={}
    for other in ("group","probe"):
        inc=totals["incremental"]
        base=totals[other]
        delta=[]
        for r in rows.values():
            def effort(mode):
                return sum(e["update"]["vm"]+e["read"]["vm"] for e in r["plans"][mode]["events"])
            delta.append(effort("incremental")-effort(other))
        sample=np.bincount(ix,weights=delta)[draws].sum(1)/counts
        extra=inc["update"]["vm"]-base["update"]["vm"]
        saved=base["read"]["vm"]-inc["read"]["vm"]
        pairs[other]=dict(mean=float(np.mean(delta)),ci95=np.quantile(sample,[.025,.975]).tolist(),
                          more=sum(d>0 for d in delta),less=sum(d<0 for d in delta),ties=sum(d==0 for d in delta),
                          update_extra=extra,read_saved=saved,reads_per_update_crossing=extra/saved if saved>0 else None)
    return dict(n=len(rows),projects=len(projects),engine=sqlite3.sqlite_version,logical_states=len(rows)*len(STAGES),
                stages=stage_sums,totals=totals,pairs=pairs,tests=check_corner_cases())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    rows=run()
    summary=aggregate(rows)
    dest=HERE/"results.json"
    if args.verify and read(dest)["engine"]!=summary["engine"]:
        old=read(HERE/"per_query.json.gz")
        assert old.keys()==rows.keys()
        for q,record in rows.items():
            for mode in MODES:
                assert [e["result"] for e in record["plans"][mode]["events"]]==[e["result"] for e in old[q]["plans"][mode]["events"]]
        print("Exact packets and ranks reproduced. VM/storage comparisons require SQLite",read(dest)["engine"])
    else:
        store(HERE/"per_query.json.gz",rows,args.verify)
        store(dest,summary,args.verify)
    print(summary["n"],summary["logical_states"],summary["engine"],summary["tests"])
    print(summary["totals"])
    print(summary["pairs"])

if __name__=="__main__":
    main()
