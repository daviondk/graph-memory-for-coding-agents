"""Replay a growing SQLite inverted index. One global lookup returns all matching keys."""
import argparse
from collections import Counter
import hashlib
import sqlite3
import numpy as np

from freeze import PLANS, Client, compact, inputs, load, save, seal
from plans import raw

FUSED = """SELECT p.source, a.body FROM posting AS p
JOIN archive AS a ON a.source=p.source WHERE p.file=? ORDER BY p.source"""
# The index is populated only for sources wider than four. No client filter list is sent.
LIMITED = """SELECT p.source, coalesce(p.reply,a.body) FROM posting AS p
LEFT JOIN archive AS a ON a.source=p.source AND p.reply IS NULL
WHERE p.file=? ORDER BY p.source"""


class Server:
    def __init__(self, mode):
        self.mode = mode
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE archive(source BLOB PRIMARY KEY, width INTEGER NOT NULL, body BLOB NOT NULL) WITHOUT ROWID;
            CREATE TABLE posting(file INTEGER NOT NULL, source BLOB NOT NULL, reply BLOB,
                                 PRIMARY KEY(file,source)) WITHOUT ROWID;
        """)
        self.empty_pages = self.pages()
        self.observed_selects = 0
        self.active = False
        def trace(sql):
            if self.active and sql.lstrip().upper().startswith("SELECT"):
                self.observed_selects += 1
        self.db.set_trace_callback(trace)

    def pages(self):
        return self.db.execute("PRAGMA page_count").fetchone()[0] * self.db.execute("PRAGMA page_size").fetchone()[0]

    def write(self, i, words, replies):
        key = i.to_bytes(8, "big")
        self.db.execute("INSERT INTO archive VALUES(?,?,?)", (key, len(words), raw(words)))
        if self.mode != "Fused" and len(words) <= 4:
            return
        if not replies:
            replies = [None] * len(words)
        assert len(words) == len(replies)
        self.db.executemany("INSERT INTO posting VALUES(?,?,?)", [(q, key, v) for q, v in zip(words, replies)])

    def query(self, q):
        self.active = True
        try:
            return list(self.db.execute(FUSED if self.mode == "Fused" else LIMITED, (q,)))
        finally:
            self.active = False

    def finish(self, meter):
        archive, ab = self.db.execute("SELECT COUNT(*),coalesce(sum(length(body)),0) FROM archive").fetchone()
        keys, prepared, replies = self.db.execute(
            "SELECT COUNT(*),count(reply),coalesce(sum(length(reply)),0) FROM posting").fetchone()
        if self.mode != "Fused":
            assert not self.db.execute("""SELECT 1 FROM posting p JOIN archive a ON a.source=p.source
                                         WHERE a.width<=4 LIMIT 1""").fetchone()
        assert self.observed_selects == meter["sql"] and prepared == meter["built_replies"]
        meter.update(archive_bytes=ab, postings=keys, posting_key_model=15*keys, reply_write_bytes=replies,
                     page_bytes=self.pages(), empty_page_bytes=self.empty_pages)
        assert archive == meter["sources"]


def oracle(words_by_source, q):
    return [(i, words) for i, words in enumerate(words_by_source) if q in words]


def replay(rows, frozen=None):
    meters = {name: Counter() for name in PLANS}
    clients, servers = {name: Client(name) for name in PLANS}, {name: Server(name) for name in PLANS}
    hist, seen = [], set()
    demand = Counter()
    try:
        for i, (words, calls) in enumerate(rows):
            assert len(set(words)) == len(words)
            hist.append(words)
            for name in PLANS:
                c, db, m = clients[name], servers[name], meters[name]
                replies = c.write(words, replies=True)
                db.write(i, words, replies)
                m.update(sources=1, mentions=len(words), client_bytes=len(c.codes[i]), built_replies=len(replies),
                         build_candidate_tests=len(words)*len(replies),
                         uniform_build_high_fields=(len(words)-1)*len(replies) if name=="UniformParts" else 0)
            if frozen is not None:
                assert frozen[i][0] == len(words) and len(frozen[i][1]) == len(calls)
            for j, (step, q) in enumerate(calls):
                gold = oracle(hist, q)
                old = sum(h < i for h, _ in gold)
                last = bool(gold and gold[-1][0] == i)
                duplicate = len({v for _, v in gold}) < len(gold)
                caller = sum(8 + (52 * len(record) + 7) // 8 for _, record in gold)
                wide = any(len(h) > 5 for h in hist)
                fives = any(len(h) == 5 for h in hist)
                demand.update(requests=1, empty=not gold, multiple=len(gold)>1, old_only=old>0 and not last,
                              with_old=old>0, latest_hit=last, answer_rows=len(gold), old_rows=old,
                              repeated_q=q in seen, matching_duplicate_rows=duplicate, caller_bytes=caller,
                              wide_prefix=wide, only_small_prefix=not wide and not fives,
                              five_no_wide_prefix=fives and not wide,
                              ideal_extra_five_skips=fives and not wide and all(len(w) != 5 for _,w in gold))
                seen.add(q)
                mask = 0
                for bit, name in enumerate(PLANS):
                    c, db, m = clients[name], servers[name], meters[name]
                    fetch, operations = c.route(q)
                    m.update(operations)
                    found = c.local(q, m)
                    local_ids = set(found)
                    actual = db.query(q) if fetch else []
                    assert [key for key, _ in actual] == sorted(set(key for key, _ in actual))
                    for packed_id, payload in actual:
                        assert type(packed_id) is bytes and len(packed_id) == 8 and type(payload) is bytes
                        key = int.from_bytes(packed_id, "big")
                        assert 0 <= key <= i and key not in local_ids
                        found[key] = c.decode(key, q, payload)
                    assert sorted(found.items()) == gold, (i, step, name)
                    data = sum(len(blob) for _, blob in actual)
                    keys = sum(len(key) for key, _ in actual)
                    m.update(requests=1, sql=fetch, sql_without_rows=fetch and not actual, return_rows=len(actual),
                             returned_key_model=keys, blob_bytes=data, frame_bytes=16*fetch,
                             modeled_bytes=16*fetch + keys + data, caller_bytes=caller,
                             local_matches=len(local_ids), remote_decodes=len(actual))
                    mask |= int(fetch) << bit
                if frozen is not None:
                    assert frozen[i][1][j] == [step, mask]
        for name in PLANS:
            servers[name].finish(meters[name])
    finally:
        for db in servers.values():
            db.db.close()
    return dict(demand=dict(demand), methods={m: dict(v) for m, v in meters.items()})


def summarize(tasks):
    names = list(PLANS)
    demand = sum((Counter(row["demand"]) for row in tasks), Counter())
    methods = {m: sum((Counter(row["methods"][m]) for row in tasks), Counter()) for m in names}
    active = [r for r in tasks if r["demand"].get("requests", 0)]
    projects = sorted({r["project"] for r in active})
    by_project = np.array([projects.index(r["project"]) for r in active])
    count = np.bincount(by_project, minlength=len(projects))
    pairs = [("Adaptive","Xor"), ("Adaptive","Fused"), ("UniformParts","Adaptive"), ("UniformParts","Fused"),
             ("Xor","Fused")]
    contrasts, macros = {}, {}
    for metric in ("sql", "modeled_bytes"):
        rates = {m: np.array([r["methods"][m].get(metric, 0) / r["demand"]["requests"] for r in active])
                 for m in names}
        macros[metric] = {m: float(rates[m].mean()) for m in names}
        rng = np.random.default_rng(840615)
        sample = rng.integers(len(projects), size=(10000, len(projects)))
        denom = count[sample].sum(axis=1)
        for a,b in pairs:
            diff = rates[a] - rates[b]
            grouped = np.bincount(by_project, weights=diff, minlength=len(projects))
            sims = grouped[sample].sum(axis=1) / denom
            contrasts.setdefault(a+"-"+b, {})[metric] = dict(mean=float(diff.mean()),
                ci=np.quantile(sims, [.025,.975]).tolist(), lower=int(np.sum(diff<0)),
                ties=int(np.sum(diff==0)), higher=int(np.sum(diff>0)))
    return dict(sessions=len(tasks), active_tasks=len(active), active_projects=len(projects),
                demand=dict(demand), methods={m:dict(v) for m,v in methods.items()}, macros=macros, contrasts=contrasts)


def fixtures():
    # Two equal sources, a latest-only hit, old-only hit, multiple hit, miss and repeated q.
    cases = [((), []), ((7,2), [(1,7)]), ((7,2), [(2,7),(3,3)]),
             ((32,64,96,128,160), [(4,64),(5,7)]),
             ((9,2,64,5,7,10), [(6,64),(7,7),(8,555),(9,9)])]
    r = replay(cases)
    assert r["demand"]["matching_duplicate_rows"] == 3 and r["demand"]["old_only"] == 1
    wide = tuple(range(209))
    data = replay([(wide, [(1,0),(2,208),(3,4000)])])
    assert all(v["sql"] == 3 for v in data["methods"].values())


def grade():
    assert load("seal.json") == seal()
    fixtures()
    forecasts = load("forecasts.json.gz")
    ledger = {}
    for panel,sid,task,project,rows in inputs():
        key = panel + "/" + sid
        t,p,h,records = forecasts[key]
        assert (t,p,h) == (task,project,hashlib.sha256(compact(rows)).hexdigest()) and len(records)==len(rows)
        ledger[key] = dict(project=project,task=task,**replay(rows,records))
    assert ledger.keys() == forecasts.keys()
    panels = {k.split("/")[0] for k in ledger}
    summary = {}
    for panel in sorted(panels):
        tasks = [r for key,r in sorted(ledger.items()) if key.startswith(panel+"/")]
        assert len({r["task"] for r in tasks}) == len(tasks)
        summary[panel] = summarize(tasks)
    return ledger,summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    ledger,summary = grade()
    save("ledger.json.gz",ledger,args.verify)
    save("results.json",summary,args.verify)
    print(summary["Cursor3"]["contrasts"]["Adaptive-Xor"]["sql"])
