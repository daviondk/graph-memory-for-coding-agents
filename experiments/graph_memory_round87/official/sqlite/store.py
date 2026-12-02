"""Transactional history of ranked outputs and three plans for serving the same CountFloor packet."""
from collections import Counter
import sqlite3

from archive import Reader, pack


class Store:
    def __init__(self, mode):
        self.mode = mode
        self.db = sqlite3.connect(":memory:", isolation_level=None, cached_statements=0)
        self.db.execute("PRAGMA page_size=1024")
        self.db.execute("PRAGMA temp_store=MEMORY")
        self.active = None

    def measured(self, fn, *args):
        counts = dict(vm=0, statements=0, returned=0, changed=0)
        def advance():
            counts["vm"] += 1
            return 0
        def statement(text):
            counts["statements"] += 1
        self.active = counts
        self.db.set_progress_handler(advance, 1)
        self.db.set_trace_callback(statement)
        old = self.db.total_changes
        try:
            result = fn(*args)
        finally:
            counts["changed"] = self.db.total_changes - old
            self.db.set_progress_handler(None, 0)
            self.db.set_trace_callback(None)
            self.active = None
        return result, counts

    def rows(self, sql, args=()):
        records = self.db.execute(sql, args).fetchall()
        if self.active is not None:
            self.active["returned"] += len(records)
        return records

    def setup(self):
        self.db.execute("CREATE TABLE edge(source INTEGER, pos INTEGER, file INTEGER NOT NULL, "
                        "PRIMARY KEY(source,pos), UNIQUE(source,file)) WITHOUT ROWID")
        self.db.execute("CREATE INDEX by_file ON edge(file,pos)")
        self.db.execute("CREATE INDEX by_position ON edge(pos,source,file)")
        if self.mode == "incremental":
            self.db.execute("CREATE TABLE file_stat(file INTEGER PRIMARY KEY, degree INTEGER, first INTEGER) WITHOUT ROWID")
            self.db.execute("CREATE INDEX by_degree ON file_stat(degree,first DESC)")
            self.db.execute("CREATE TABLE tail(degree INTEGER PRIMARY KEY, last INTEGER) WITHOUT ROWID")
            self.db.executemany("INSERT INTO tail VALUES(?,0)", ((h,) for h in range(1,5)))

    def update(self, source, new_row, interrupt=False):
        assert len(new_row) == len(set(new_row)) <= 20
        self.db.execute("BEGIN")
        try:
            old = dict(self.rows("SELECT pos,file FROM edge WHERE source=? ORDER BY pos", (source,)))
            new = dict(enumerate(new_row,1))
            delta = [pos for pos in sorted(old.keys() | new.keys()) if old.get(pos) != new.get(pos)]
            affected = set()
            for pos in delta:
                if pos in old:
                    affected.add(old[pos])
                    self.db.execute("DELETE FROM edge WHERE source=? AND pos=?", (source,pos))
            for pos in delta:
                if pos in new:
                    affected.add(new[pos])
                    self.db.execute("INSERT INTO edge VALUES(?,?,?)", (source,pos,new[pos]))
            if affected and self.mode == "incremental":
                self.maintain(affected)
            if interrupt:
                raise RuntimeError("interrupted test transaction")
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return {"changed_slots":len(delta),"affected_files":len(affected)}

    def maintain(self, files):
        for f in sorted(files):
            [(degree,first)] = self.rows("SELECT count(*),min(pos) FROM edge WHERE file=?", (f,))
            if degree:
                self.db.execute("INSERT INTO file_stat VALUES(?,?,?) ON CONFLICT(file) DO UPDATE SET "
                                "degree=excluded.degree, first=excluded.first WHERE file_stat.degree<>excluded.degree "
                                "OR file_stat.first<>excluded.first", (f,degree,first))
            else:
                self.db.execute("DELETE FROM file_stat WHERE file=?", (f,))
        maximum = 0
        for degree in range(4,0,-1):
            values = self.rows("SELECT first FROM file_stat WHERE degree=? ORDER BY first DESC LIMIT 1", (degree,))
            if values:
                maximum = max(maximum,values[0][0])
            self.db.execute("UPDATE tail SET last=? WHERE degree=? AND last<>?", (maximum,degree,maximum))

    def group(self):
        return {f:(n,r) for f,n,r in self.rows("SELECT file,count(*),min(pos) FROM edge GROUP BY file")}

    def profile(self, grouped):
        if self.mode == "incremental":
            return [n for n, in self.rows("SELECT last FROM tail ORDER BY degree")]
        if self.mode == "probe":
            maxima = dict(self.rows("SELECT degree,max(first) FROM (SELECT count(*) AS degree,min(pos) AS first "
                                    "FROM edge GROUP BY file) GROUP BY degree"))
        else:
            maxima = Counter()
            for n,r in grouped.values():
                maxima[n] = max(maxima[n],r)
        return [max((maxima.get(i,0) for i in range(h,5)), default=0) for h in range(1,5)]

    def query(self, lengths):
        grouped = self.group() if self.mode=="group" else {}
        header = pack(self.profile(grouped),5)
        packets = [header]
        client = Reader(lengths,"count_tail",header)
        known = set()
        answer = client.certified(5)
        for pos in range(1, max(lengths,default=0)+1):
            ids = bytearray()
            counts = []
            rows = self.rows("SELECT source,file FROM edge WHERE pos=? ORDER BY source", (pos,))
            assert [s for s,_ in rows] == [s for s,n in enumerate(lengths) if n>=pos]
            for source,f in rows:
                ids.extend(f.to_bytes(2,"big"))
                if f in known:
                    continue
                known.add(f)
                if self.mode=="group":
                    degree = grouped[f][0]
                elif self.mode=="probe":
                    [(degree,)] = self.rows("SELECT count(*) FROM edge WHERE file=?", (f,))
                else:
                    [(degree,)] = self.rows("SELECT degree FROM file_stat WHERE file=?", (f,))
                counts.append(degree-1)
            packet = bytes(ids)+pack(counts,2)
            packets.append(packet)
            client.advance(packet,2)
            answer = client.certified(5)
            if answer is not None:
                break
        assert answer is not None
        return answer, packets, client.entries

    def storage(self):
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        pages = self.db.execute("PRAGMA page_count").fetchone()[0]
        free = self.db.execute("PRAGMA freelist_count").fetchone()[0]
        data = self.db.serialize()
        assert len(data) == pages*page_size
        return dict(bytes=len(data),pages=pages,free=free)
