"""Local explanation view over the original SQLite source-withdrawal database."""
from argparse import ArgumentParser
from contextlib import closing, contextmanager
from functools import lru_cache
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
sys.path.insert(0,str(ROUND / "service"))
from app import handler as service_handler
from database import create, get_window, open_read, ranking
sys.path.insert(0,str(ROUND / "bitmap"))
from operators import bitmap
from reach import Index, decide
from certificates import explain, sources_from_world, world_from_sources

EXAMPLES = {
    "independent": ("2", "05c022e2bc903633c081", 16, "independent", "40"),
    "grouped": ("3", "0c0c9303ff9033d80f4b", 4, "grouped", "4339409859939438"),
}


@contextmanager
def archive(path):
    if path:
        yield path
    else:
        with tempfile.TemporaryDirectory(dir=HERE, prefix=".explain-") as directory:
            p = Path(directory) / "memory.sqlite"
            create(p)
            yield p


def endpoints(db_path):
    @lru_cache(maxsize=len(EXAMPLES))
    def prepared(key):
        if key not in EXAMPLES:
            raise ValueError("Unknown example.")
        run, token, stop, mode, default = EXAMPLES[key]
        with closing(open_read(db_path)) as db:
            session = db.execute("SELECT id FROM session WHERE run=? AND token=?", (run,token)).fetchone()
            if session is None:
                raise LookupError("Example session is missing in this archive.")
            w = get_window(db, session["id"], stop, mode)
        fixed, *groups = w["masks"]
        events = [(r["width"], list(map(int,r["files"]))) for r in w["events"]]
        maps = bitmap(events,fixed,groups)
        index = Index(events,fixed,groups)
        def events_of(m):
            return [r["seq"] for i,r in enumerate(w["events"]) if m >> i & 1]
        return w, fixed, groups, maps, index, events_of(fixed), [events_of(g) for g in groups]

    @lru_cache(maxsize=256)
    def first(key, raw):
        _, fixed, groups, _, index, _, _ = prepared(key)
        mask, _ = decide(index,raw,"forced")
        return None if mask is None else world_from_sources(mask,fixed,groups)

    def state(key, requested_file, value):
        w,fixed,groups,maps,index,pinned,event_groups = prepared(key)
        raw_string = requested_file if requested_file is not None else EXAMPLES[key][-1]
        if raw_string not in w["names"]:
            raise ValueError("Choose a file present in this example.")
        raw = int(raw_string)
        g = len(groups)
        current = (1<<g)-1 if value is None else int(value)
        bits = maps[raw]
        certificate = explain(g,current,bits)
        source_mask = sources_from_world(current,fixed,groups)
        with closing(open_read(db_path)) as db:
            current_row = next((r for r in ranking(db,w,source_mask) if r["file"]==raw_string),None)
        assert bool(bits >> current & 1) == bool(current_row and current_row["rank"]==2)
        arbitrary = first(key,raw)
        assert (arbitrary is None and not bits) or (arbitrary is not None and bits >> arbitrary & 1)
        return dict(case=key,session=w["session"],run=w["run"],stop=w["stop"],mode=w["mode"],
                    groups=event_groups,pinned=pinned,world=current,worlds=1<<g,
                    file=raw_string,alias=w["names"][raw_string],files=sorted(w["names"].items(),key=lambda z:z[1]),
                    rank=current_row["rank"] if current_row else None,
                    score=current_row["score"] if current_row else None,
                    witnesses=bits.bit_count(),arbitrary=arbitrary,**certificate)
    return state


def handler(path):
    parent = service_handler(path)
    state = endpoints(path)

    class ExplanationService(parent):
        def do_GET(self):
            address = urlsplit(self.path)
            if address.path in ("/explain","/explain/"):
                self.answer(200,(HERE/"index.html").read_bytes(),"text/html; charset=utf-8")
                return
            if address.path!="/explain/api":
                return super().do_GET()
            try:
                query=parse_qs(address.query,keep_blank_values=True)
                if set(query)-{"case","file","world"} or any(len(v)!=1 for v in query.values()):
                    raise ValueError("Unexpected or repeated parameter.")
                payload=state(query.get("case",["independent"])[0],query.get("file",[None])[0],query.get("world",[None])[0])
                status=200
            except (ValueError,LookupError) as err:
                status,payload=400,dict(error=str(err))
            self.answer(status,json.dumps(payload,separators=(",",":")).encode(),"application/json; charset=utf-8")
    return ExplanationService


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path)
    parser.add_argument("--port",default=8766,type=int)
    args=parser.parse_args()
    with archive(args.db) as p, ThreadingHTTPServer(("127.0.0.1",args.port),handler(p)) as http:
        print(f"http://127.0.0.1:{http.server_port}/explain",flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
