"""Paired, version-conditioned posting retrieval on chronological Git prefixes."""
import argparse
from bisect import bisect_left
from collections import Counter, OrderedDict, defaultdict
from contextlib import closing
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import zlib

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round60/succinct"))
import pyroaring
from formats import Encoder, number, unpack_list, varints
from run_lazy import prepare

BEST = lru_cache(maxsize=16384)(Encoder("best"))
PANELS = {"r60": EXP / "graph_memory_round60/panel/events.json.gz",
          "r59": EXP / "graph_memory_round59/holdout/events.json.gz"}
MODES = ("full", "version", "delta", "adaptive", "journal", "journal_gated")
GAPS = (4, 16, 64)


def u(*integers):
    return varints(integers)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def pack_state(cut, retained):
    body = bytearray(u(cut, len(retained)))
    for f, ids in retained.items():
        packed = BEST(ids)
        body += u(f, len(packed)) + packed
    return bytes(body)


def unpack_state(body):
    cut, pos = number(body, 0)
    n, pos = number(body, pos)
    retained = {}
    for _ in range(n):
        f, pos = number(body, pos)
        size, pos = number(body, pos)
        retained[f] = unpack_list(body[pos:pos + size])
        pos += size
    assert pos == len(body)
    return cut, retained


def journal_packet(rows):
    # Event IDs are implicit in the ordered contiguous row sequence.
    raw = b"".join(u(len(files)) + varints(v-p for p, v in zip((-1, *files), files))
                   for files in rows)
    return min((b"R"+raw, b"Z"+zlib.compress(raw, 9)), key=len)


def journal_replay(blob, cut, f, old):
    raw = blob[1:] if blob[:1] == b"R" else zlib.decompress(blob[1:])
    ids = list(old)
    pos, event = 0, cut
    while pos < len(raw):
        n, pos = number(raw, pos)
        member = -1
        for _ in range(n):
            gap, pos = number(raw, pos)
            member += gap
            if member == f:
                ids.append(event)
        event += 1
    return tuple(ids), event


def persist(path, blob):
    # Exactly one new SQLite DB connection across each side of the stop.
    t0 = perf_counter_ns()
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY, payload BLOB)")
        db.execute("INSERT OR REPLACE INTO snapshot VALUES(1,?)", (blob,))
        db.commit()
    tsave = perf_counter_ns()-t0
    file_size = path.stat().st_size
    t0 = perf_counter_ns()
    with closing(sqlite3.connect(path)) as db:
        readback = db.execute("SELECT payload FROM snapshot WHERE id=1").fetchone()[0]
    tload = perf_counter_ns()-t0
    assert readback == blob
    return unpack_state(readback), dict(write_bytes=len(blob), read_bytes=len(readback),
                                        db_file_bytes=file_size, write_ns=tsave, read_ns=tload)


def control(body, request, tag):
    response = tag + body
    assert len(tag) == 1 and response[1:] == body
    return [len(request) + len(response), len(body)]


def fetch(db, f, prefix, start=0):
    return tuple(r[0] for r in db.execute(
        "SELECT event FROM incidence WHERE file=? AND event>=? AND event<? ORDER BY event",
        (f, start, prefix)))


def execute(db, offline, f, t, cut, saved):
    gold = tuple(i for i, body in enumerate(offline[:t]) if f in body)
    if f == -1:
        # The existing B interface already knows an unseen name has no history.
        assert gold == () and f not in saved
        return dict(hit=False, prior_ids=0, n_ids=0, sha256_P=digest(b""),
                    missing_prefix_error=0, status="unknown", added=None,
                    cost={m:[0,0] for m in MODES}, reset_wire=0,
                    marked_partial_wire=0, journal_packet=0)
    full = BEST(fetch(db, f, t))
    direct = unpack_list(full)
    assert direct == gold
    cached = saved.get(f)
    warm = cached is not None
    if warm:
        assert cached == tuple(i for i in gold if i < cut)
    rq = b"F"+u(f)
    full_cost = control(full, rq, b"F")
    arms = {"full":full_cost}
    result = {"hit":warm, "prior_ids":len(cached or ()), "n_ids":len(gold),
              "sha256_P":digest(varints(gold)), "missing_prefix_error":0}
    if warm:
        fence = cached[-1]+1 if cached else 0
        version, = db.execute("SELECT max(event) FROM incidence WHERE file=? AND event<?",
                              (f,t)).fetchone()
        unchanged = (version+1 if version is not None else 0) == fence
        condition_req = b"V"+u(f, fence)
        vbody = b"" if unchanged else full
        assert (cached if unchanged else unpack_list(vbody)) == gold
        arms["version"] = control(vbody, condition_req, b"S" if unchanged else b"F")
        # Client sends its last known event ID + 1. No need for the pause fence.
        found = fetch(db, f, t, fence)
        delta = BEST(tuple(i-fence for i in found)) if found else b""
        back = tuple(i+fence for i in unpack_list(delta)) if delta else ()
        assert cached + back == gold
        arms["delta"] = control(delta, b"D"+u(f, fence), b"D" if found else b"S")
        use_delta = len(delta) < len(vbody)
        hybrid_body = delta if use_delta else vbody
        hybrid_tag = b"S" if unchanged else (b"D" if use_delta else b"F")
        if hybrid_tag == b"S":
            hybrid_answer = cached
        elif hybrid_tag == b"D":
            hybrid_answer = cached + tuple(x+fence for x in unpack_list(hybrid_body))
        else:
            hybrid_answer = unpack_list(hybrid_body)
        assert hybrid_answer == gold
        arms["adaptive"] = control(hybrid_body, b"A"+u(f, fence), hybrid_tag)
        result["missing_prefix_error"] = int(bool(cached) and cached[1:] + back != gold)
        if cached:
            # Marking a truncated prefix incomplete forces a full request.
            assert unpack_list(full) == gold and cached[1:] + back != gold
        result.update(status="same" if unchanged else "changed", added=len(found))
    else:
        arms.update(version=full_cost, delta=full_cost, adaptive=full_cost)
        result.update(status="miss", added=None)
    # Fetch file-membership BLOBs through SQLite's event primary key.
    rows = db.execute("SELECT body FROM events WHERE event>=? AND event<? ORDER BY event",
                      (cut,t)).fetchall()
    packet = journal_packet([unpack_list(r[0]) for r in rows])
    jreq = b"J"+u(cut)
    jcost = control(packet, jreq, b"J")
    if warm:
        restored, ending = journal_replay(packet, cut, f, cached)
        assert ending == t and restored == gold
    else:
        jcost = [a+b for a,b in zip(jcost, full_cost)]
    arms["journal"] = jcost
    arms["journal_gated"] = jcost if warm else full_cost
    result.update(cost=arms,
                  # Per-key resets/marked partial entries have no trustworthy prefix.
                  reset_wire=full_cost[0], marked_partial_wire=full_cost[0],
                  journal_packet=len(packet))
    return result


def build(path, events):
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE events(event INTEGER PRIMARY KEY, body BLOB NOT NULL);
        CREATE TABLE incidence(file INTEGER, event INTEGER, PRIMARY KEY(file,event)) WITHOUT ROWID;
    """)
    for j, files in enumerate(events):
        db.execute("INSERT INTO events VALUES(?,?)", (j, BEST(tuple(sorted(files)))))
        db.executemany("INSERT INTO incidence VALUES(?,?)", ((f,j) for f in files))
    db.commit()
    return db


def replay(stream, graph_path, state_path):
    ops,_ = prepare(stream, "B")
    events = [frozenset(o[3]) for o in ops if o[0] == "w"]
    assert [o[1] for o in ops if o[0]=="w"] == list(range(len(events)))
    queries = []
    observed = defaultdict(list)
    lru = OrderedDict()
    snapshots = {}
    cursor = 0
    start = len(events)//2
    for op in ops:
        if cursor >= start and (cursor-start)%8 == 0 and cursor not in snapshots:
            snapshots[cursor] = {f:tuple(observed[f]) for f in lru}
        if op[0] == "w":
            for f in op[3]:
                observed[f].append(cursor)
            cursor += 1
        else:
            f = op[1]
            queries.append((cursor, f))
            if f == -1:
                continue
            lru[f] = True
            lru.move_to_end(f)
            if len(lru) > 8:
                lru.popitem(last=False)
    positions = [t for t,_ in queries]
    samples = []
    with closing(build(graph_path, events)) as db:
        for cut, saved in snapshots.items():
            next_reads = {gap:bisect_left(positions, cut+gap) for gap in GAPS}
            if min(next_reads.values()) >= len(queries):
                continue
            (check, retained), prices = persist(state_path, pack_state(cut, saved))
            assert cut == check and retained == saved
            for gap,i in next_reads.items():
                if i == len(queries):
                    continue
                t, f = queries[i]
                out = execute(db, events, f, t, cut, retained)
                out.update(cut=cut, target=t, query_index=i, anchor=f, pause=gap,
                           n_keys=len(saved), **prices)
                samples.append(out)
    return samples


def aggregate(rows):
    counter = Counter()
    for r in rows:
        counter["episodes"] += 1
        counter[r["status"]] += 1
        for k in ("write_bytes","read_bytes","write_ns","read_ns",
                  "missing_prefix_error","reset_wire","marked_partial_wire"):
            counter[k] += r[k]
        for mode, (frame, body) in r["cost"].items():
            counter[mode+"_frame"] += frame
            counter[mode+"_body"] += body
            counter[mode+"_restart"] += frame + (r["write_bytes"]+r["read_bytes"] if mode!="full" else 0)
    return dict(counter)


def summary(cases):
    groups = {}
    projects = {}
    for gap in GAPS:
        for panel in PANELS:
            ps = {n:[r for r in rs if r["pause"]==gap] for n,rs in cases.items()
                  if n.startswith(panel+"/")}
            rows = sum(ps.values(), [])
            key = f"{panel}/{gap}"
            by_status = {s:aggregate([r for r in rows if r["status"]==s])
                         for s in ("same","changed","miss","unknown")}
            groups[key] = {"all":aggregate(rows),"states":by_status}
            projects[key] = {n:aggregate(rs) for n,rs in ps.items()}
    return {"groups":groups,"projects":projects}


def write_json(path, data):
    raw = (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=None if path.suffix==".gz" else 2)+"\n").encode()
    path.write_bytes(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def inputs():
    return {k:digest(v.read_bytes()) for k,v in PANELS.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    rawfile = HERE/"runs.json.gz"
    metadata = dict(protocol=digest((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")),
                    inputs=inputs(), format="r61-resume-1")
    if args.verify:
        raw = json.loads(gzip.decompress(rawfile.read_bytes()))
        assert all(raw[k]==v for k,v in metadata.items())
        assert summary(raw["cases"]) == json.loads((HERE/"results.json").read_bytes())
        print("Verified raw aggregates and fingerprints", len(raw["cases"]))
        return
    cases = {}
    with TemporaryDirectory(dir=HERE) as tmp:
        tmp = Path(tmp)
        for panel, source in PANELS.items():
            for n,stream in json.loads(gzip.decompress(source.read_bytes())).items():
                graph = tmp/"graph.sqlite"
                checkpoint = tmp/"state.sqlite"
                cases[panel+"/"+n] = replay(stream, graph, checkpoint)
                graph.unlink()
                if checkpoint.exists():
                    checkpoint.unlink()
                print(panel,n,len(cases[panel+"/"+n]),flush=True)
    write_json(rawfile, dict(cases=cases, python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                             pyroaring=pyroaring.__version__, **metadata))
    write_json(HERE/"results.json", summary(cases))


if __name__=="__main__":
    main()
