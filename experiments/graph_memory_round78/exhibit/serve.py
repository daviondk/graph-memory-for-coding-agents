"""Diagnose incompatible source protections using a read-only graph memory archive."""
import argparse
from contextlib import closing
from functools import lru_cache
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"conflicts"))
from dual import bits, build_index, diagnose
from prefix_view import prefix_api
from importlib.util import module_from_spec, spec_from_file_location
spec = spec_from_file_location("r77exhibit",EXP/"graph_memory_round77/exhibit/serve.py")
old = module_from_spec(spec)
spec.loader.exec_module(old)
sys.path.insert(0,str(EXP/"graph_memory_round75/prior"))
from scope import bitmap

EXAMPLE = json.loads((HERE.parent/"conflicts/example.json").read_bytes())
CAPS = ("unlimited","minimum","minimum_plus_one")


def prepare(dbpath):
    @lru_cache(maxsize=24)
    def window(sid, stop, mode, target):
        with closing(old.open_read(dbpath)) as db:
            if sid == 0:
                run, _, token, _ = EXAMPLE["window"]
                sid = db.execute("SELECT id FROM session WHERE run=? AND token=?", (run,token)).fetchone()[0]
            current = old.get_window(db,sid,stop,mode)
            initial = old.ranking(db,current,current["full"])
        if str(target) not in current["names"]:
            raise ValueError("File is outside this window")
        events = [(e["width"],list(map(int,e["files"]))) for e in current["events"]]
        fixed, *groups = current["masks"]
        universum = (1<<len(groups))-1
        ranked = bitmap(events,fixed,groups)
        weights = [sum(len(paths) for i,(_,paths) in enumerate(events) if g>>i&1) for g in groups]
        worlds = []
        for bit in bits(ranked.get(target,0)):
            removed = universum ^ (bit.bit_length()-1)
            price = sum(v for i,v in enumerate(weights) if removed>>i&1)
            worlds.append((price,removed.bit_count(),removed))
        worlds.sort()
        place = next(r["rank"] for r in initial if int(r["file"]) == target)
        return current, groups, worlds, place

    @lru_cache(maxsize=72)
    def budgeted(sid,stop,mode,target,budget):
        current, groups, worlds, place = window(sid,stop,mode,target)
        if budget not in CAPS:
            raise ValueError("Unknown budget")
        if not worlds:
            return current, groups, worlds, place, [], [], None, None
        price, _, base = worlds[0]
        cap = None if budget == "unlimited" else price+int(budget == "minimum_plus_one")
        allowed = [row for row in worlds if cap is None or row[0] <= cap]
        traces, cores = build_index(base,(row[2] for row in allowed))
        return current, groups, allowed, place, traces, cores, cap, base

    def reply(sid,stop,mode,target,budget,keep):
        current, groups, allowed, place, traces, cores, cap, base = budgeted(sid,stop,mode,target,budget)
        base_mask = base or 0
        if keep < 0 or keep & ~base_mask:
            raise ValueError("Select groups from the original optimal withdrawal")
        result = dict(alias=current["names"][str(target)], sid=current["sid"], original_rank=place, budget=budget,
                      cap=cap, base=base, keep=keep, original_cost=None if not allowed else allowed[0][0],
                      conflicts=[], release=0, alternatives=[], witness=None)
        if base is None:
            return result
        conflicts, release = diagnose(keep,traces,cores)
        result.update(conflicts=conflicts, release=release)
        if release:
            result["alternatives"] = sorted({keep&t for t in traces if (keep&t).bit_count() == release.bit_count()})
        restored = keep ^ release
        price,_,removed = next(row for row in allowed if not row[2] & restored)
        dropped = sum(g for j,g in enumerate(groups) if removed>>j&1)
        with closing(old.open_read(dbpath)) as db:
            top = old.ranking(db,current,current["full"] ^ dropped)[:3]
        assert len(top)>=2 and int(top[1]["file"])==target
        result["witness"] = dict(remaining=restored,removed=removed,price=price,ranking=top)
        return result
    return reply


def handler(path):
    reply = prepare(path)
    prefixes = prefix_api(path, old, EXAMPLE)
    class Exhibit(old.handler(path)):
        def do_GET(self):
            address = urlsplit(self.path)
            if address.path in ("/diagnose","/diagnose/"):
                self.answer(200,(HERE/"index.html").read_bytes(),"text/html; charset=utf-8")
                return
            if address.path in ("/stream","/stream/"):
                self.answer(200,(HERE/"stream.html").read_bytes(),"text/html; charset=utf-8")
                return
            if address.path == "/api/stream":
                try:
                    query = parse_qs(address.query, keep_blank_values=True, max_num_fields=1)
                    if set(query)-{"stop"}:
                        raise ValueError("Unknown parameter")
                    data = prefixes(int(query.get("stop",[1])[0]))
                    status = 200
                except (ValueError,LookupError,OverflowError) as err:
                    status,data = 400,{"error":str(err)}
                self.answer(status,json.dumps(data,separators=(",",":")).encode(),"application/json; charset=utf-8")
                return
            if address.path != "/api/diagnose":
                super().do_GET()
                return
            try:
                query = parse_qs(address.query, keep_blank_values=True, max_num_fields=8)
                if set(query)-{"sid","stop","mode","file","budget","keep"} or any(len(v)!=1 for v in query.values()):
                    raise ValueError("Unknown or duplicate parameter")
                def get(name,default):
                    return query.get(name,[default])[0]
                default_example = not set(query) & {"sid","stop","mode","file"}
                data = reply(int(get("sid",0)),int(get("stop",EXAMPLE["window"][3])),
                             get("mode",EXAMPLE["window"][1]),int(get("file",EXAMPLE["target"])),
                             get("budget","unlimited"),int(get("keep",EXAMPLE["core"] if default_example else 0)))
                status = 200
            except (ValueError,LookupError,OverflowError) as err:
                status,data = 400,{"error":str(err)}
            self.answer(status,json.dumps(data,separators=(",",":")).encode(),"application/json; charset=utf-8")
    return Exhibit


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db",type=Path)
    cli.add_argument("--port",type=int,default=8778)
    args = cli.parse_args()
    with old.archive(args.db) as path,ThreadingHTTPServer(("127.0.0.1",args.port),handler(path)) as server:
        print(f"http://127.0.0.1:{server.server_port}/diagnose",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
