"""Freeze all five exact-plan output digests on the same recorded Cursor sessions."""
import argparse
import importlib.util
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from forecast import EXP, STREAM, cases, digest, output_digest, session
from prepare import save

MODULE=STREAM/"tiny"
sys.path.insert(0,str(MODULE))
spec=importlib.util.spec_from_file_location("r82_published_tiny_bench",MODULE/"bench.py")
tiny=importlib.util.module_from_spec(spec)
spec.loader.exec_module(tiny)


def freeze(verify):
    source=[MODULE/"plans.py",MODULE/"bench.py",STREAM/"indexed"/"indexes.py",STREAM/"study.py",
            HERE.parent/"forecasts.json.gz",HERE/"PROTOCOL_RU.md",HERE/"freeze.py"]
    hashes={p.relative_to(EXP).as_posix():digest(p) for p in source}
    out={}
    for uid,(run,task,events) in cases().items():
        out[uid]=dict(run=run,task=task,
                      digests={n:output_digest(session(f,events)) for n,f in tiny.PLANS.items()})
    save(HERE/"forecasts.json.gz",dict(inputs=hashes,rows=out),verify)
    print(len(out),"Cursor sessions",digest(HERE/"forecasts.json.gz"))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)
