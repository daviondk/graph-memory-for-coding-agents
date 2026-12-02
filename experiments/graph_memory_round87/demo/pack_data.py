"""Bundle the same anonymous, project-disjoint transfer panels used for the experiments."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import argparse

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]


def read(path):
    payload = path.read_bytes()
    return json.loads(gzip.decompress(payload) if path.suffix==".gz" else payload)


def make():
    clock = EXP / "graph_memory_round86/adaptive_read/correction"
    src = read(clock/"native.json.gz")
    roster = read(clock/"task_metrics.json.gz")
    data = [(r["panel"],sid,*src[sid]) for sid,r in roster.items() if r["panel"].startswith("July")]
    for panel, folder in (("Claude3","next_read_external"),("Claude4","next_read_replication")):
        path = EXP/"graph_memory_round71"/folder
        episodes = read(path/"episodes.json.gz")
        assert sha256((path/"episodes.json.gz").read_bytes()).hexdigest() == read(path/"source.json")["files"]["episodes.json.gz"]
        for sid,ep in episodes.items():
            rows = [(cut,files) for _,cut,_,files in ep["search"]]
            opens = [(s,e,f) for s,e,ok,f in ep["reads"] if ok and e is not None and f is not None]
            data.append((panel,sid,rows,opens))
    sessions = {}
    for panel,sid,rows,opens in sorted(data):
        # IDs are first-seen aliases within a session. They never enter ranks or tie-breaking.
        vocabulary = {}
        def alias(f):
            return vocabulary.setdefault(f,len(vocabulary)+1)
        sessions[sid] = dict(panel=panel,search=[(t,[alias(f) for f in files]) for t,files in rows],
                             opens=[(s,e,alias(f)) for s,e,f in opens])
    weights = read(HERE.parent/"ranking/results.json")["train"]["fits"]["Flat"]["weights"]
    return dict(weights=weights,sessions=sessions)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    p=HERE/"sessions.json.gz"
    body=(json.dumps(make(),sort_keys=True,separators=(",",":"))+"\n").encode()
    if args.collect:
        with p.open("xb") as f:
            f.write(gzip.compress(body,mtime=0))
    assert gzip.decompress(p.read_bytes())==body
    print(len(json.loads(body)["sessions"]), "sessions,",p.stat().st_size,"bytes")
