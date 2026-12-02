"""Run real SELECTs against a covering index and compare every decoded ordered tuple."""
import argparse
from collections import Counter
import sqlite3

import numpy as np
import tagcodec as tc
import snapshot as snap
from sqlcodec import pack, unpack

ARMS = tc.MODES + ("Literal", "Fused", "Full", "Native")
GATE = "SELECT data FROM archive WHERE id=? AND EXISTS (SELECT 1 FROM posting WHERE source=? AND file=?)"


def varpack(words):
    buf = bytearray()
    for x in words:
        while x >= 128:
            buf.append(128 | (x & 127))
            x >>= 7
        buf.append(x)
    return bytes(buf)


def varunpack(blob):
    words = []
    x = shift = 0
    for b in blob:
        x |= (b & 127) << shift
        if b & 128:
            shift += 7
        else:
            words.append(x)
            x = shift = 0
    if shift:
        raise ValueError("truncated varint")
    return tuple(words)


class Archive:
    def __init__(self, mode):
        self.mode = mode
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE archive(id INTEGER PRIMARY KEY, data BLOB NOT NULL);
            CREATE TABLE posting(source INTEGER, file INTEGER, reply BLOB NOT NULL,
                                 PRIMARY KEY(source,file)) WITHOUT ROWID;
        """)
        self.states = {}
        self.count = Counter()
        self.selects = 0
        self.db.set_trace_callback(self.trace)

    def trace(self, statement):
        if statement.startswith("SELECT "):
            self.selects += 1

    def write(self, index, words, frozen, omitted):
        d = len(words)
        native = self.mode == "Native"
        blob = varpack(words) if native else pack(words)
        self.db.execute("INSERT INTO archive VALUES (?,?)", (index, blob))
        mode = self.mode
        replies = None
        if not words or mode == "Full" or (mode == "Native" and len(blob) <= 26):
            kind, code = "local", blob
        elif mode in ("Fused", "Native") or d > 5:
            kind, code = "fused", b""
            replies = (b"",) * d
        elif d < 5:
            kind, code = "local", blob
        elif mode == "Literal":
            kind = "literal"
            code = pack(words[:omitted] + words[omitted+1:])
        else:
            kind = "coded"
            code, replies = tc.encode(mode, words)
            assert code.hex() == frozen[mode]
            if mode != "Partial":
                t, _ = tc.read_tags(mode, code)
                self.count[f"width5_t{t}"] += 1
        self.states[index] = (d, kind, code)
        if replies is not None:
            self.db.executemany("INSERT INTO posting VALUES (?,?,?)",
                                ((index, x, r) for x, r in zip(words, replies, strict=True)))
            self.count.update(postings=d, posting_key_model=15*d, posting_reply_bytes=sum(map(len,replies)))
        self.count.update(sources=1, archive_bytes=len(blob), client_bytes=len(code),
                          sources5=int(d == 5))

    def query(self, index, q, omitted, mask):
        d, kind, code = self.states[index]
        self.count.update(requests=1, requests5=int(d == 5))
        native = self.mode == "Native"
        if kind == "local":
            words = varunpack(code) if native else unpack(code, d)
            return words if q in words else ()
        if kind == "coded":
            possible = tc.candidates(self.mode, code, q)
            assert bool(possible) == bool(mask & (1 << tc.MODES.index(self.mode)))
            if not possible:
                self.count["local_rejections5"] += 1
                return ()
            row = self.db.execute("SELECT reply FROM posting WHERE source=? AND file=?", (index,q)).fetchone()
            payload = row[0] if row is not None else None
            answer = tc.recover(self.mode, code, q, payload)
            request_bytes = 15
        elif kind == "literal":
            resident = unpack(code, d-1)
            offset = 1 + omitted * 13 // 2
            if q in resident:
                row = self.db.execute("SELECT substr(data,?,7) FROM archive WHERE id=?",
                                      (offset,index)).fetchone()
                payload, = row
                value = int.from_bytes(payload, "big")
                missing = (value & tc.mask(52)) if omitted % 2 else value >> 4
                request_bytes = 10
            else:
                row = self.db.execute("SELECT x'' FROM archive WHERE id=? AND "
                                      "substr(hex(substr(data,?,7)),?,13)=?",
                                      (index,offset,1 + omitted%2,f"{q:013X}")).fetchone()
                payload = row[0] if row is not None else None
                missing = q
                request_bytes = 17
            answer = () if row is None else resident[:omitted] + (missing,) + resident[omitted:]
        else:
            row = self.db.execute(GATE, (index,index,q)).fetchone()
            payload = row[0] if row is not None else None
            answer = () if row is None else (varunpack(payload) if native else unpack(payload,d))
            request_bytes = 15
        size = len(payload) if payload is not None else 0
        self.count.update(sql=1, sql5=int(d==5), rows=int(row is not None), absent=int(row is None),
                          returned=size, returned5=size if d==5 else 0,
                          framed=request_bytes+1+size, framed5=request_bytes+1+size if d==5 else 0)
        return answer

    def finish(self):
        self.db.set_trace_callback(None)
        c = self.count
        assert self.selects == c["sql"]
        assert self.db.execute("SELECT count(*),coalesce(sum(length(reply)),0) FROM posting").fetchone() == (
            c["postings"], c["posting_reply_bytes"])
        assert self.db.execute("SELECT coalesce(sum(length(data)),0) FROM archive").fetchone()[0] == c["archive_bytes"]
        c["page_bytes"] = self.db.execute("PRAGMA page_size").fetchone()[0] * self.db.execute(
            "PRAGMA page_count").fetchone()[0]
        self.db.close()
        return dict(c)


def contrast(tasks, other, field):
    clusters = {}
    vals = []
    for _, (project, arms) in sorted(tasks.items()):
        n = arms["Adaptive"].get("requests", 0)
        if n:
            value = (arms["Adaptive"].get(field,0) - arms[other].get(field,0)) / n
            clusters.setdefault(project, []).append(value)
            vals.append(value)
    ordered = [clusters[p] for p in sorted(clusters)]
    lengths = np.asarray(list(map(len, ordered)))
    sums = np.asarray(list(map(sum, ordered)))
    boot = np.random.default_rng(840421).integers(len(ordered), size=(10000,len(ordered)))
    means = sums[boot].sum(axis=1) / lengths[boot].sum(axis=1)
    return dict(mean=float(np.mean(vals)), ci95=np.quantile(means,[.025,.975]).tolist(), tasks=len(vals),
                projects=len(ordered), lower=sum(x<0 for x in vals), higher=sum(x>0 for x in vals),
                tied=sum(x==0 for x in vals))


def evaluate(verify):
    seal = snap.read(snap.HERE/"seal.json")
    assert all(snap.digest(snap.HERE/f)==h for f,h in seal["files"].items())
    assert all(snap.digest(snap.EXP/f)==h for f,h in seal["sources"].items())
    forecasts = snap.read(snap.HERE/"forecasts.json.gz")
    omitted = snap.read(snap.R83/"codec/training.json")["omitted"]["5"]
    ledger, results, visited = {}, {}, set()
    for panel in snap.PANELS:
        tasks = {}
        for sid, task, project, rows in snap.sessions(panel):
            key = panel + "/" + sid
            ft, fp, pred = forecasts[key]
            assert (ft,fp,len(pred)) == (task,project,len(rows)) and task not in tasks
            visited.add(key)
            mapping = snap.addresses(panel,sid,rows)
            arms = {}
            for mode in ARMS:
                db = Archive(mode)
                for i,(r, frozen) in enumerate(zip(rows,pred,strict=True)):
                    d, codes, calls = frozen
                    words = r.words if mode == "Native" else tuple(mapping[x] for x in r.words)
                    assert d == len(words)
                    db.write(i, words, codes, omitted)
                    for (step, x), (seq, mask) in zip(r.queries,calls,strict=True):
                        q = x if mode == "Native" else mapping[x]
                        answer = db.query(i, q, omitted, mask)
                        target = words if x in r.words else ()
                        if step != seq or answer != target:
                            raise ValueError((mode,key,i,seq,"ordered answer"))
                        db.count.update(hits=int(bool(target)), hits5=int(bool(target) and d==5))
                arms[mode] = db.finish()
            tasks[task] = (project, arms)
        ledger[panel] = tasks
        pooled = {}
        for m in ARMS:
            total = Counter()
            for project, by_method in tasks.values():
                total.update(by_method[m])
            pooled[m] = dict(total)
        results[panel] = dict(totals=pooled, adaptive_minus={m:{v:contrast(tasks,m,v)
                             for v in ("sql","returned","framed")} for m in ARMS if m != "Adaptive"})
        print(panel, pooled["Adaptive"]["requests"], results[panel]["adaptive_minus"]["Xor"]["framed"])
    assert visited==set(forecasts)
    # Convert tuples to their JSON array representation for byte-independent verification.
    plain = {p:{t:list(v) for t,v in ts.items()} for p,ts in ledger.items()}
    snap.save("ledger.json.gz", plain, verify)
    snap.save("results.json", dict(sqlite=sqlite3.sqlite_version, panels=results), verify)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    if not __debug__:
        raise RuntimeError("Run without -O")
    evaluate(args.verify)
