"""Explore protection certificates with exhaustive, independently ranked SQL worlds."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from math import lcm
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
sys.path.insert(0, str(ROUND / "sql"))
from engine import connect, read
sys.path.insert(0, str(ROUND / "protect"))
from study import inputs

SCENES = ("4-0fe638809695f65ec335-4", "4-395fb137178f2bed1926-5")
CONTRACTS = ("leader", "set", "ordered")
ASSETS = {"/":("index.html","text/html"), "/style.css":("style.css","text/css"), "/app.js":("app.js","text/javascript")}
WORLD_SQL = (HERE / "worlds.sql").read_text(encoding="utf-8")


class Scene:
    def __init__(self, uid, case, protection, shortlist):
        events, fixed, groups = case
        self.id = uid
        self.g = len(groups)
        self.full = (1 << self.g)-1
        self.scale = lcm(*(den for den, paths in events))
        self.case = case
        db = self.db = connect(case)
        db.execute("PRAGMA query_only=OFF")
        db.execute("CREATE TEMP TABLE config(full INTEGER)")
        db.execute("INSERT INTO config VALUES (?)", (self.full,))
        db.execute("CREATE TEMP TABLE fees AS SELECT gid, COUNT(*) AS price FROM mention GROUP BY gid")
        db.executescript(WORLD_SQL)
        db.execute("PRAGMA query_only=ON")
        self.ranks = {mask:self.rank(mask) for mask in range(self.full+1)}
        self.aliases = {r["id"]: "F" + str(i) for i,r in enumerate(self.ranks[self.full],1)}
        assert self.ranks[self.full][0]["id"] == str(protection["leader"])
        assert [r["id"] for r in self.ranks[self.full][:3]] == list(map(str, shortlist["paths"]))
        self.optima = {}
        for mode in CONTRACTS:
            self.optima[mode] = {}
            for price, field in (("groups","cardinality"), ("mentions","fee")):
                # The two sort expressions are constants from this loop, independent of HTTP data.
                best = db.execute(f"""SELECT mask, cardinality, fee FROM certificate
                    WHERE contract=? AND failures=0 ORDER BY {field},mask LIMIT 1""",(mode,)).fetchone()
                self.optima[mode][price] = dict(zip(("mask","groups","mentions"),best,strict=True))
            if mode == "leader":
                assert self.optima[mode]["groups"]["groups"] == protection["unit"]["costs"]["exact"]
                assert self.optima[mode]["mentions"]["mentions"] == protection["price"]["costs"]["exact"]
            else:
                assert self.optima[mode]["mentions"]["mentions"] == shortlist[mode]["minimum"]
        self.fees = dict(db.execute("SELECT gid,price FROM fees"))
        self.events = {j:[i for i in range(len(events)) if bits & (1 << i)]
                       for j,bits in enumerate([fixed, *groups],-1)}
        self.contrib = {j:{} for j in self.events}
        for file_id, gid, vote in db.execute("SELECT file,gid,vote FROM group_stats"):
            self.contrib[gid][str(file_id)] = vote

    def rank(self, mask):
        rows = self.db.execute("""SELECT file,position,score,latest FROM ranking WHERE mask=? ORDER BY position""",(mask,))
        return [{"id":str(p),"rank":i,"score":v,"last":t} for p,i,v,t in rows]

    def query(self, mode, price, protected, retained):
        if mode not in CONTRACTS or price not in ("groups","mentions"):
            raise ValueError("Invalid contract or cost.")
        if not (0 <= protected <= self.full and 0 <= retained <= self.full and retained & protected == protected):
            raise ValueError("The retained world must include every protected group.")
        count, failing, fee = self.db.execute("""SELECT compatible,failures,fee FROM certificate
            WHERE mask=? AND contract=?""",(protected,mode)).fetchone()
        worlds = self.db.execute("""SELECT mask,errors FROM severity
            WHERE contract=? ORDER BY mask""",(mode,)).fetchall()
        worst = self.db.execute("""SELECT mask FROM severity WHERE contract=? AND errors>0 AND (mask & ?)=?
            ORDER BY errors DESC,mask LIMIT 1""",(mode,protected,protected)).fetchone()
        assert (worst is None) == (failing == 0)
        optimum = self.optima[mode][price]
        result = {"id":self.id,"mode":mode,"price":price,"protected":protected,"retained":retained,
                  "full":self.full,"scale":self.scale,"fixed_price":self.fees[-1],"protection_price":fee,
                  "aliases":self.aliases,"compatible":count,"failures":failing,"worst":None if worst is None else worst[0],
                  "optimum":optimum,"optima":self.optima[mode],
                  "contract_optima":{key:vals[price] for key,vals in self.optima.items()},
                  "full_rank":self.ranks[self.full],"current_rank":self.rank(retained),
                  "worlds":[{"mask":m,"errors":n,"allowed":m & protected == protected,
                             "top":[r["id"] for r in self.ranks[m][:3]]} for m,n in worlds],
                  "sources":[{"group":g,"price":self.fees[g],"events":seq,"votes":self.contrib[g]}
                             for g, seq in self.events.items()]}
        return result


def load():
    cases = {uid:case for uid,panel,task,case in inputs() if uid in SCENES}
    old = read(ROUND / "protect/answers.json.gz")
    lists = read(ROUND / "protect/shortlist/answers.json.gz")
    return {uid:Scene(uid,cases[uid],old[uid],lists[uid]) for uid in SCENES}


def serve(port):
    scenes = load()

    class Handler(BaseHTTPRequestHandler):
        def send_value(self, status, value, mime="application/json"):
            raw = value if isinstance(value, bytes) else json.dumps(value,ensure_ascii=True,separators=(",",":")).encode()
            self.send_response(status)
            self.send_header("Content-Type",mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            url = urlsplit(self.path)
            args = parse_qs(url.query)
            if url.path in ASSETS:
                name,mime = ASSETS[url.path]
                self.send_value(200,(HERE/name).read_bytes(),mime)
            elif url.path == "/api/catalog":
                self.send_value(200,{"scenes":SCENES,"contracts":CONTRACTS})
            elif url.path == "/api/query":
                try:
                    scene = scenes[args.get("id",[SCENES[0]])[0]]
                    p = int(args.get("protected",["0"])[0])
                    r = int(args.get("retained",[str(p)])[0])
                    data = scene.query(args.get("mode",["leader"])[0],args.get("price",["mentions"])[0],p,r)
                except (KeyError,ValueError):
                    self.send_value(400,{"error":"invalid_query"})
                else:
                    self.send_value(200,data)
            else:
                self.send_value(404,{"error":"not_found"})

        def log_message(self,*_):
            pass

    try:
        with HTTPServer(("127.0.0.1",port),Handler) as server:
            print(f"http://127.0.0.1:{server.server_port}",flush=True)
            server.serve_forever()
    finally:
        for scene in scenes.values():
            scene.db.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",default=8781,type=int)
    serve(cli.parse_args().port)
