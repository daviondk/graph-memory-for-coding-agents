"""Paired SQLite/TCP reads on dense, thinned and historical sparse Git schedules."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import platform
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
POINT = HERE.parent/"point_refill"
sys.path.insert(0,str(POINT))
from run_points import BlockStore, load, play, prepare, write
from point import Partial, endpoint
sys.path.insert(0,str(HERE.parent/"point_audit"))
from check import History, Shadow, rank_bytes

PROTOCOL = "8bf84f1d44ce9c50fba5e656165b4f1ee2d47401bb289e1af98ee6e02b231267"
SOURCES = {"new":("panel","c3d5c3035f95fad2ee084a1a6b5f686e637329c65ef81b9a64e1e1234a9c5937"),
           "confirmation":("confirmation","2ac0ec02a40e6bf2e2cc7578f480d98b9ebe24bf317e0733612c4230957b8189")}
MODES = ("B","T","L")
ARMS = ("frontier","threats")
CAPS = (1024,4096)
WIDTHS = (12,8)


def selected(mode,t,n,sha,paths):
    if not 2 <= len(paths) <= 64:
        return None
    h = int(sha,16)
    if mode=="L":
        return paths[(h//11)%len(paths)] if t>=n//2 and h%11==0 else None
    if t<64 or (mode=="T" and h%11):
        return None
    return paths[h%len(paths)]


def operations(stream,mode):
    raw,_ = prepare(stream,"long" if mode=="L" else "B")
    positions = iter([(t,sha) for t,(sha,p) in enumerate(stream)
                      if selected("L" if mode=="L" else "B",t,len(stream),sha,p) is not None])
    out = []
    schedule = []
    written = 0
    fence = sum(2<=len(p)<=64 for _,p in stream)//2
    for op in raw:
        if op[0]=="w":
            written += 1
        else:
            t,sha = next(positions)
            if mode=="T" and int(sha,16)%11:
                continue
            if written>=fence:
                schedule.append([t,sha,written,op[1]])
        out.append(op)
    assert next(positions,None) is None
    cut = 0
    for at,op in enumerate(out):
        if op[0]=="w" and op[1]+1==fence:
            cut=at+1
            break
    return out,cut,schedule


def replays(job):
    panel,repo,stream = job
    windows={}
    cases={}
    with TemporaryDirectory(dir=HERE,prefix="frequency-") as temp:
        base=Path(temp)/"warm.sqlite"
        target=Path(temp)/"active.sqlite"
        for mode in MODES:
            ops,cut,schedule = operations(stream,mode)
            windows[mode] = schedule
            if not base.exists():
                with closing(BlockStore(base,"filelist",True)) as db:
                    for op in ops[:cut]:
                        if op[0]=="w":
                            assert db.append(*op[1:])
                    assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
            for cap in CAPS:
                for width in WIDTHS:
                    for arm in ARMS:
                        shutil.copyfile(base,target)
                        if schedule:
                            case = play(target,ops[cut:],(cap,width,arm))
                        else:
                            # Preserve short histories even when SHA thinning selects no read at all.
                            reader = Partial(cap,arm,width)
                            with closing(BlockStore(target,"filelist")) as db, endpoint(target) as (_,ledger,sql):
                                for op in ops[cut:]:
                                    assert op[0]=="w" and db.append(*op[1:])
                                    reader.update(op[3])
                            tx,rx,wire=ledger.seal()
                            assert not sql and not wire and reader.cache.peak==0
                            case=dict(rows=[],rank_sha=sha256().hexdigest(),tx_sha=tx,rx_sha=rx,peak=0)
                        cases[f"{mode}/{cap}/{width}/{arm}"] = case
                        target.unlink()
    return "/".join((panel,repo)),dict(windows=windows,cases=cases)


def independently_check(stream,block,previous,panel,repo):
    counts=Counter()
    for mode in MODES:
        shadows = {f"{mode}/{c}/{w}/{a}":Shadow(c,w,a) for c in CAPS for w in WIDTHS for a in ARMS}
        graph=History()
        fence=sum(2<=len(p)<=64 for _,p in stream)//2
        nth=0
        rank_hash=sha256()
        for t,(sha,paths) in enumerate(stream):
            names=paths if len(paths)<=64 else []
            name=selected(mode,t,len(stream),sha,names)
            if name is not None and len(graph.bodies)>=fence:
                anchor=graph.by_name.get(name,-1)
                tie=Counter(i for group in graph.recent for i in group)
                gold=graph.sorted_rank(anchor,graph.edges[anchor],tie)
                rank_hash.update(rank_bytes(gold))
                assert block["windows"][mode][nth]==[t,sha,len(graph.bodies),anchor]
                for key,client in shadows.items():
                    case=block["cases"][key]
                    row=case["rows"][nth]
                    client.inspect(graph,anchor,tie,gold,row)
                    if mode=="B":
                        _,cap,width,arm=key.split("/")
                        archived=previous[f"{panel}/{cap}/{width}/{arm}/{repo}"]["rows"][nth]
                        assert row==archived
                        counts["matching_archived_dense_rows"]+=1
                    counts["verified_query_rows"]+=1
                    counts["actual_roundtrips"]+=bool(row[3])
                nth+=1
            changed=graph.advance(names)
            for shadow in shadows.values():
                shadow.write(graph,changed)
        assert nth==len(block["windows"][mode])
        for key,client in shadows.items():
            case=block["cases"][key]
            assert len(case["rows"])==nth and case["rank_sha"]==rank_hash.hexdigest()
            assert case["peak"]==client.peak
            assert case["tx_sha"]==client.tx.hexdigest() and case["rx_sha"]==client.rx.hexdigest()
    assert block["windows"]["T"]==[x for x in block["windows"]["B"] if int(x[1],16)%11==0]
    return counts


def stats(rows):
    c=Counter()
    for row in rows:
        c["queries"]+=1
        c[row[2]]+=1
        c["request"]+=len(row[3])//2
        c["reply"]+=len(row[4])//2
        if row[3]:
            c["rpc"]+=1
            cost=row[6]
            c["sql_bytes"]+=cost.get("posting_bytes",0)+cost.get("body_bytes",0)
            c["sql_calls"]+=cost.get("posting_calls",0)+cost.get("body_calls",0)
            c["targets"]+=cost.get("point_targets",0)
    c["wire"]=c["request"]+c["reply"]
    return c


def anchors(win):
    names=[a for _,_,_,a in win]
    seen=set()
    reused=0
    unknown=0
    for a in names:
        if a<0:
            unknown+=1
            continue
        reused+=a in seen
        seen.add(a)
    return dict(n=len(names),known_reads=len(names)-unknown,unknown_reads=unknown,
                distinct_known=len(seen),reused=reused)


def analyze(archive,streams,references):
    checks=Counter()
    groups={}
    seen={}
    for full,block in archive["projects"].items():
        panel,repo=full.split("/",1)
        checks.update(independently_check(streams[panel][repo],block,references[panel],panel,repo))
        for mode,win in block["windows"].items():
            seen[full+"/"+mode]=anchors(win)
        selected_index={s[0] for s in block["windows"]["T"]}
        for key,case in block["cases"].items():
            mode,cap,width,arm=key.split("/")
            versions={mode:case["rows"]}
            if mode=="B":
                versions["B[T]"]=[r for s,r in zip(block["windows"]["B"],case["rows"],strict=True)
                                 if s[0] in selected_index]
            for label,rows in versions.items():
                group=f"{panel}/{label}/{cap}/{width}/{arm}"
                summary=groups.setdefault(group,dict(projects={},total=Counter()))
                s=stats(rows)
                summary["projects"][repo]=dict(s)
                summary["total"].update(s)
    assert len(archive["projects"])==12
    return dict(counts=dict(checks),anchors=seen,groups=groups)


def contrasts(groups):
    out={}
    for panel in SOURCES:
        for cap in CAPS:
            for width in WIDTHS:
                result={}
                for mode in ("B","B[T]","T","L"):
                    key=f"{panel}/{mode}/{cap}/{width}"
                    control=groups[key+"/frontier"]
                    point=groups[key+"/threats"]
                    full=control["total"]
                    limited=point["total"]
                    n=full["queries"]
                    gain=full["wire"]-limited["wire"]
                    gains={repo:control["projects"][repo]["wire"]-g["wire"]
                           for repo,g in point["projects"].items()}
                    result[mode]=dict(queries=n,saved_bytes=gain,saved_per_read=gain/n,
                                      share_saved=gain/full["wire"],full_rpc_share=full["rpc"]/n,
                                      point_rpc_share=limited["rpc"]/n,project_savings=gains)
                result["matched_change_per_read"]=result["T"]["saved_per_read"]-result["B[T]"]["saved_per_read"]
                out[f"{panel}/{cap}/{width}"]=result
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--workers",type=int,default=3)
    args=parser.parse_args()
    protocol=(HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")
    assert sha256(protocol).hexdigest()==PROTOCOL
    streams={}
    references={}
    for panel,(folder,seal) in SOURCES.items():
        p=HERE.parent/folder/"events.json.gz"
        assert sha256(p.read_bytes()).hexdigest()==seal
        streams[panel]=load(p)
        p=POINT/("new-frames.json.gz" if panel=="new" else "confirm-frames.json.gz")
        references[panel]=load(p)["cases"]
    fp=HERE/"frames.json.gz"
    if args.verify:
        raw=load(fp)
    else:
        raw=dict(protocol=PROTOCOL,source_sha256={k:x[1] for k,x in SOURCES.items()},sqlite=sqlite3.sqlite_version,
                 python=platform.python_version(),projects={})
        jobs=[(p,repo,events) for p,repos in streams.items() for repo,events in repos.items()]
        with ProcessPoolExecutor(max_workers=args.workers) as workers:
            for name,block in workers.map(replays,jobs):
                raw["projects"][name]=block
        write(fp,raw)
    assert raw["protocol"]==PROTOCOL and raw["source_sha256"]=={k:x[1] for k,x in SOURCES.items()}
    result=analyze(raw,streams,references)
    result["archive_sha256"]=sha256(fp.read_bytes()).hexdigest()
    effects=contrasts(result["groups"])
    if args.verify:
        assert result==load(HERE/"results.json")
        assert effects==load(HERE/"contrasts.json")
    else:
        write(HERE/"results.json",result)
        write(HERE/"contrasts.json",effects)
    print(result["counts"],"file SHA",result["archive_sha256"])


if __name__=="__main__":
    main()
