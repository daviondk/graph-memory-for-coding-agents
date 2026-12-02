"""Explore minimum group withdrawals in archived histories with an independent SQLite ranking."""
import argparse
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from math import lcm
from pathlib import Path
import sqlite3
import sys
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
EXP = ROUND.parent
DEFAULT = "short-00d2a1c686bec78b90afbae22c1f0812d00f1186e32178b87a8cf176942a25a1"
DEFAULT_RIVAL = 6
PHASE = "4-a36f6233e0f21a65ba05-6"
PHASE_RIVAL = 239326631330592
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}
REPORTS = {"/notes/margin": ROUND / "margin" / "REPORT_RU.md",
           "/notes/planner": ROUND / "planner" / "REPORT_RU.md",
           "/notes/previous": EXP / "graph_memory_round79" / "cert" / "REPORT_RU.md"}
RANK = """
    SELECT file, SUM(vote) AS score, MAX(tag) AS latest
    FROM mentions WHERE window = ? AND (grp < 0 OR ((1 << grp) & ?) = 0)
    GROUP BY file ORDER BY score DESC, latest DESC
"""


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def phase_input():
    sys.path.insert(0, str(EXP / "graph_memory_round71/groups_external"))
    from core import windows
    phase = next(w for w in windows("4") if "4-" + w["session"] + "-" + str(w["stop"]) == PHASE)
    return {"events": phase["events"], "fixed": phase["blocks"][-1], "groups": phase["blocks"][:-1]}


def histories():
    ledger = read(ROUND / "margin/answers.json.gz")
    priced = read(ROUND / "margin/priced/answers.json.gz")
    for w in read(EXP / "graph_memory_round75/transfer/roster.json.gz"):
        uid = "short-" + w["key"]
        if uid not in ledger:
            continue
        base, prices = ledger[uid], priced[uid]
        assert base["leader"] == prices["leader"]
        pairs = {int(p): (base["witnesses"]["Packed"][p], f["masks"]["Budget"], f["best_at_min_count"])
                 for p, f in prices["files"].items()}
        yield uid, w, w["family"], base["leader"], pairs, prices["widths"]
    phase = read(ROUND / "margin/priced/phases/answers.json.gz")[PHASE]["data"]
    pairs = {r[0]: (r[1], r[6], r[5]) for r in phase["pairs"]}
    yield PHASE, phase_input(), "Claude Code", phase["leader"], pairs, phase["prices"]


class Archive:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("""CREATE TABLE mentions (
            window TEXT, grp INTEGER, seq INTEGER, pos INTEGER, file INTEGER, vote INTEGER, tag INTEGER,
            PRIMARY KEY(window, seq, pos)) WITHOUT ROWID""")
        self.windows = {}
        self.sql_costs = {}
        for uid, w, family, leader, pairs, prices in histories():
            events, groups = w["events"], w["groups"]
            size = max(len(row) for _, row in events) + 1
            scale = lcm(*(den for den, _ in events))
            owners = {i: g for g, mask in enumerate(groups) for i in range(len(events)) if mask & (1 << i)}
            sources = {i: [] for i in [-1, *range(len(groups))]}
            mentions = []
            for i, (den, row) in enumerate(events):
                group = owners.get(i, -1)
                assert (group == -1) == bool(w["fixed"] & (1 << i))
                sources[group].append(i)
                mentions.extend((uid, group, i, pos, p, scale // den, (i + 1) * size - pos)
                                for pos, p in enumerate(row))
            self.db.executemany("INSERT INTO mentions VALUES (?,?,?,?,?,?,?)", mentions)
            assert prices == [sum(len(events[i][1]) for i in sources[j]) for j in range(len(groups))]
            names = sorted([leader, *pairs])
            assert 0 < max(names) < (1 << 53)
            aliases = {p: "F" + str(i) for i, p in enumerate(names, 1)} if uid == PHASE else {}
            self.windows[uid] = {"family": family, "events": len(events), "groups": len(groups),
                                 "scale": scale, "sources": sources, "leader": leader, "pairs": pairs,
                                 "prices": prices, "aliases": aliases}
        assert len(self.windows) == 81 and DEFAULT in self.windows
        self.db.commit()
        self.db.execute("PRAGMA query_only=ON")

    def catalog(self):
        return {"default": DEFAULT, "rival": DEFAULT_RIVAL, "phase": PHASE, "phase_rival": PHASE_RIVAL,
                "windows": [{"id": uid, "family": w["family"], "files": len(w["pairs"]) + 1,
                             "groups": w["groups"]} for uid, w in sorted(self.windows.items())]}

    def ranks(self, uid, mask):
        rows = self.db.execute(RANK, (uid, mask))
        return [{"file": p, "rank": i, "score": s, "latest": t} for i, (p, s, t) in enumerate(rows, 1)]

    def verify_minima(self, uid):
        if uid not in self.sql_costs:
            info = self.windows[uid]
            leader = info["leader"]
            costs = {p: {"groups": None, "mentions": None, "at_min_count": None} for p in info["pairs"]}
            for mask in range(1 << info["groups"]):
                k = mask.bit_count()
                price = self.price(uid, mask)
                ordered = self.ranks(uid, mask)
                if mask == 0:
                    assert ordered[0]["file"] == leader
                for rank in ordered:
                    p = rank["file"]
                    if p == leader:
                        break
                    values = costs[p]
                    if values["groups"] is None or k < values["groups"]:
                        values["groups"], values["at_min_count"] = k, price
                    elif k == values["groups"]:
                        values["at_min_count"] = min(values["at_min_count"], price)
                    if values["mentions"] is None or price < values["mentions"]:
                        values["mentions"] = price
            for p, (unit, priced, at_min) in info["pairs"].items():
                assert costs[p] == {"groups": None if unit is None else unit.bit_count(),
                                    "mentions": None if priced is None else self.price(uid, priced),
                                    "at_min_count": at_min}
            self.sql_costs[uid] = costs
        return self.sql_costs[uid]

    def price(self, uid, mask):
        return sum(c for j,c in enumerate(self.windows[uid]["prices"]) if mask & (1 << j))

    def state(self, uid, rival, mask, objective="groups"):
        w = self.windows[uid]
        if objective not in ("groups", "mentions"):
            raise ValueError("Неизвестная целевая величина.")
        if not 0 <= mask < 1 << w["groups"]:
            raise ValueError("Маска выходит за границы окна.")
        initial = self.ranks(uid, 0)
        rival = initial[1]["file"] if rival is None else rival
        costs = self.verify_minima(uid)
        if rival not in costs:
            raise ValueError("Выберите соперника исходного лидера.")
        leader = initial[0]["file"]
        unit, priced, at_min = w["pairs"][rival]
        alternatives = {name: None if m is None else {"mask": m, "groups": m.bit_count(), "mentions": self.price(uid, m)}
                        for name, m in (("groups", unit), ("mentions", priced))}
        witness = unit if objective == "groups" else priced
        minimum = costs[rival][objective]
        after = self.ranks(uid, mask)

        def ahead(rows):
            ids = [r["file"] for r in rows]
            return rival in ids and (leader not in ids or ids.index(rival) < ids.index(leader))

        for m in {unit, priced} - {None}:
            assert ahead(self.ranks(uid, m))
        totals = {(g, p): value for g, p, value in self.db.execute("""
            SELECT grp, file, SUM(vote) FROM mentions WHERE window = ? AND file IN (?,?)
            GROUP BY grp, file""", (uid, leader, rival))}
        sources = [{"group": g, "events": seq, "price": None if g < 0 else w["prices"][g],
                    "leader": totals.get((g, leader), 0),
                    "rival": totals.get((g, rival), 0), "retained": g == -1 or not mask & (1 << g)}
                   for g, seq in w["sources"].items()]
        return {"id": uid, "family": w["family"], "scale": w["scale"], "groups": w["groups"],
                "events": w["events"], "leader": leader, "rival": rival, "mask": mask,
                "minimum": minimum, "witness": witness, "objective": objective, "aliases": w["aliases"],
                "alternatives": alternatives, "min_price_at_min_count": at_min, "current_price": self.price(uid, mask),
                "archived_plan": ("Unit" if uid == PHASE else "Packed") if objective == "groups" else "Budget",
                "verified_worlds": 1 << w["groups"], "ahead": ahead(after),
                "sources": sources, "before": initial, "after": after,
                "rivals": [{"file": r["file"], "minimum": costs[r["file"]][objective]} for r in initial[1:]]}


def serve(port):
    archive = Archive()

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, value, mime="application/json"):
            raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            url = urlsplit(self.path)
            args = parse_qs(url.query)
            english = args.get("lang", ["ru"])[0] == "en"
            if url.path in ASSETS:
                name, mime = ASSETS[url.path]
                self.respond(200, (HERE / name).read_bytes(), mime)
            elif url.path in REPORTS:
                report = REPORTS[url.path]
                if not report.is_file() and url.path == "/notes/margin":
                    report = report.with_name("PROTOCOL_RU.md")
                self.respond(200, report.read_bytes(), "text/plain")
            elif url.path == "/api/catalog":
                self.respond(200, archive.catalog())
            elif url.path == "/api/world":
                try:
                    uid = args["id"][0]
                    rival = int(args["rival"][0]) if "rival" in args else None
                    value = archive.state(uid, rival, int(args.get("mask", ["0"])[0]), args.get("objective", ["groups"])[0])
                except (KeyError, ValueError):
                    message = ("Check the window, rival, objective and withdrawal mask." if english
                               else "Проверьте окно, файл, цель и маску отзыва.")
                    self.respond(400, {"error": message})
                else:
                    self.respond(200, value)
            else:
                self.respond(404, {"error": "Page not found." if english else "Страница не найдена."})

        def log_message(self, *_):
            pass

    try:
        with HTTPServer(("127.0.0.1", port), Handler) as server:
            print(f"http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    finally:
        archive.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8780)
    serve(parser.parse_args().port)
