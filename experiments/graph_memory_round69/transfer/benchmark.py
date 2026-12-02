"""Use the registered codec's physical plans and exact workload on the external streams."""
import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import sqlite3

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("r69_tagged_codec",HERE.parent/"codec/bench.py")
codec=importlib.util.module_from_spec(spec)
spec.loader.exec_module(codec)
codec.HERE=HERE  # Only the location of ephemeral SQLite files differs.


def load_panel(label):
    rows=codec.read(HERE/(label+".json.gz"))
    return [[(n,tuple(ps)) for _,n,ps in es] for _,es in sorted(rows.items()) if es]


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    timings=codec.read(HERE/"times.json.gz") if args.verify else {}
    output={}
    for label in ("swe-agent","nvidia"):
        streams=load_panel(label)
        if not streams:
            output[label]={"no_queries":True}
            continue
        output[label],timings[label]=codec.measure(streams,args.verify,timings.get(label))
        print(label,{m:(v["db_bytes"],v["overhead"],v["all"],v["point"]) for m,v in output[label].items()},
              flush=True)
    codec.save(HERE/"results.json",output,args.verify)
    if not args.verify:
        codec.save(HERE/"times.json.gz",timings,False)
        codec.save(HERE/"environment.json",dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                  platform=platform.platform(),cpu=platform.machine(),
                  benchmark_sha256=hashlib.sha256((HERE.parent/"codec/bench.py").read_bytes()).hexdigest()),False)
