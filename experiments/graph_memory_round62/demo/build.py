"""Build the portable SQLite snapshots, offline page and deterministic ZIP from audited inputs."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import zipfile

from extract import iterate, read
from replay import endpoint, fetch, frame, rank, run, vint

HERE = Path(__file__).resolve().parent
SCENARIOS = [
    ("executablebooks/mdit-py-plugins",18,43,"Resolve one tie","One of eight touched files can enter the answer."),
    ("cldf/pycldf",65,51,"Certify a local answer","The recorded priorities rule out both touched files."),
    ("pyexcel/pyexcel",37,18,"Resolve several ties","A single batched request scores three competitors.")
]
FILES = ("index.html","README.md","replay.py","cases.json","examples.sqlite","verification.json")
SEAL = "360b569199d2e502f56d0abe80947e21bfa1f50544f4670351d844e70260b0f0"


def compact(data):
    return json.dumps(data,ensure_ascii=True,separators=(",",":"),sort_keys=True)


def snapshots():
    fp = HERE.parent/"point_refill/new-frames.json.gz"
    assert sha256(fp.read_bytes()).hexdigest()==SEAL
    physical = read(fp)["cases"]
    wanted = {(slug,query):(i,focus,title,comment) for i,(slug,query,focus,title,comment)
              in enumerate(SCENARIOS,start=1)}
    statefile = HERE/"examples.sqlite"
    tmp = HERE/"examples.tmp.sqlite"
    if tmp.exists():
        tmp.unlink()
    cases = []
    with sqlite3.connect(tmp) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("CREATE TABLE event (snap INTEGER, j INTEGER, members BLOB, PRIMARY KEY(snap,j)) WITHOUT ROWID")
        db.execute("CREATE TABLE posting (snap INTEGER, f INTEGER, ids BLOB, PRIMARY KEY(snap,f)) WITHOUT ROWID")
        history = read(HERE.parent/"panel/events.json.gz")
        for graph, snapshot in iterate():
            key = snapshot["repo"],snapshot["query"]
            if key not in wanted:
                continue
            num,focus,title,comment = wanted[key]
            s = dict(snapshot,case=num,focus=focus,title=title,comment=comment,
                     state_sha=history[key[0]][snapshot["sequence"]-1][0])
            assert focus in s["switch"] and s["prefix"]==len(graph.bodies)
            for attr in ("switch","new","candidates"):
                del s[attr]
            db.executemany("INSERT INTO event VALUES (?,?,?)", ((num,j,b"".join(vint(i) for i in body))
                           for j,body in enumerate(graph.bodies)))
            db.executemany("INSERT INTO posting VALUES (?,?,?)", ((num,i,b"".join(vint(j) for j in events))
                           for i,events in graph.postings.items() if events))
            sql = dict(db.execute("SELECT f,length(ids) FROM posting WHERE snap=?", (num,)))
            s["postingBytes"] = {i:sql.get(i,0) for i in [s["anchor"],*s["changed"]]}
            s["truth"] = dict(graph.edges[s["anchor"]])
            row = physical["new/1024/12/threats/"+key[0]]["rows"][key[1]]
            if row[3]:
                reply, cost = fetch(db,num,bytes.fromhex(row[3]))
                assert reply.hex()==row[4]
                assert cost=={k:v for k,v in row[6].items() if k!="point_targets"}
            s["observed"]["sql"] = row[6] if row[3] else {}
            req = frame(4,vint(s["anchor"]+1))
            full,cost = fetch(db,num,req)
            orig = physical["new/1024/12/frontier/"+key[0]]["rows"][key[1]]
            assert orig[:2]==[s["prefix"],s["anchor"]]
            if orig[3]:
                assert (orig[3],orig[4])==(req.hex(),full.hex())
            s["full"] = dict(request=req.hex(),reply=full.hex(),wire=len(req)+len(full),sql=cost,
                             observed_control=orig[2])
            cases.append(s)
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        db.commit()
    db.close()
    tmp.replace(statefile)
    cases.sort(key=lambda c:c["case"])
    assert len(cases)==len(SCENARIOS)
    cases = json.loads(compact(cases))
    (HERE/"cases.json").write_text(compact(cases)+"\n",encoding="utf-8")
    template = (HERE/"template.html").read_text(encoding="utf-8")
    (HERE/"index.html").write_text(template.replace("{{SNAPSHOTS}}",compact(cases).replace("<","\\u003c")),encoding="utf-8")
    return cases


def self_test(cases):
    settings = 0
    points = 0
    local = 0
    masks = []
    for c in cases:
        orig = c["priority"][c["focus"]]
        mask = []
        with endpoint(c["case"],HERE/"examples.sqlite") as ex:
            for priority in range(33):
                result = run(c,priority,ex,True)
                tie = c["priority"].copy()
                tie[c["focus"]] = priority
                scores = {int(i):n for i,n in c["truth"].items()}
                assert result["rank"]==rank(c,scores,tie)
                if priority==orig:
                    assert result["mode"]=="recorded"
                settings += 1
                points += bool(result["targets"])
                local += not result["targets"]
                mask.append(len(result["targets"]))
        assert len(set(mask))>=2
        masks.append(mask)
    report = dict(physical_source_sha256=SEAL, event_source_sha256=sha256((HERE.parent/"panel/events.json.gz").read_bytes()).hexdigest(),
                  cases=len(cases),case_order=[c["repo"] for c in cases],priority_settings=settings,
                  exact_rank_matches=settings,executed_point_rpcs=points,certified_local=local,
                  comparison_frontier_rpcs=settings,target_counts_by_priority=masks)
    (HERE/"verification.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")


def package():
    with zipfile.ZipFile(HERE/"candidate.zip","w") as archive:
        for name in FILES:
            entry = zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            archive.writestr(entry,(HERE/name).read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(HERE/"candidate.zip") as archive:
        assert archive.testzip() is None
        assert archive.namelist()==list(FILES)
        assert all(archive.read(name)==(HERE/name).read_bytes() for name in FILES)


if __name__=="__main__":
    cases = snapshots()
    self_test(cases)
    package()
    print("Three snapshots, 99 loopback/SQLite checks, ZIP verified.")
