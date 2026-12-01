"""Pre-specified transfer and additional equality certificates."""
import argparse
import gzip
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from run_cache import play, totals, load, HERE, R60
from run_lazy import GROUPS, source

PROTO = "883cd001b1d023bbf81913e4e1e5e8695afacaef3d799e29fb9b2356197dc2a3"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    assert sha256((HERE/"TRANSFER_PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    fp = HERE/"transfer-frames.json.gz"
    if args.verify:
        raw = load(fp)
        assert raw["protocol"] == PROTO and len(raw["cases"]) == 132
        assert totals(raw) == load(HERE/"transfer-results.json")
        print("verified",len(raw["cases"]),"additional physical replays")
        return
    cases = {}
    raw = dict(protocol=PROTO,cases=cases)
    ref = load(HERE.parent/"frontier/frames.json.gz")
    with TemporaryDirectory(dir=HERE) as tmp:
        path = Path(tmp)/"source.sqlite"
        for group, streams in [("r60",load(R60/"panel/events.json.gz")),
                               ("r59",load(R60.parent/"graph_memory_round59/holdout/events.json.gz")),
                               *((g,source(g)[0]) for g in GROUPS)]:
            methods = ("lexicographic",) if group in ("r59","r60") else ("per_partner","full_map","known","lexicographic")
            for repo,stream in streams.items():
                modes = [(c,m) for c in (1024,4096) for m in methods]
                if group in GROUPS:
                    modes.append((0,"stateless"))
                for cap,method in modes:
                    key = f"{group}/{cap}/{method}/{repo}"
                    cases[key] = play(path,stream,cap,method,ref[repo] if group=="r60" else None)
                    path.unlink()
            print(group, "finished", flush=True)
    fp.write_bytes(gzip.compress(json.dumps(raw,sort_keys=True,separators=(",",":")).encode(),mtime=0))
    (HERE/"transfer-results.json").write_text(json.dumps(totals(raw),sort_keys=True,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
