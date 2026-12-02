"""Reproduce the portable fixture and exact production modules bundled with the exhibit."""
import argparse
import ast
import gzip
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
R86 = HERE.parent
R85 = R86.parent / "graph_memory_round85"
sys.path.insert(0,str(R85 / "exhibit"))
import importlib.util
spec = importlib.util.spec_from_file_location("r85_artifact_vendor",R85 / "exhibit/vendor.py")
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)


def parts(path, names):
    text = path.read_text("utf8")
    fields = {n.name:ast.get_source_segment(text,n) for n in ast.parse(text).body if hasattr(n,"name") and n.name in names}
    if set(fields) != set(names):
        raise ValueError(f"Unresolved production symbols {path} {set(names)-set(fields)}")
    return "\n\n".join(fields[n] for n in names) + "\n"


def runtime():
    with ZipFile(BytesIO(old.source())) as z:
        modules={n:z.read(n) for n in z.namelist()}
    modules["wire.py"] = (R86 / "pushdown/wire.py").read_bytes()
    modules["reply.py"] = (R86 / "sideinfo/reply.py").read_bytes()
    modules["alternatives.py"] = (R86 / "sideinfo/standard/alternatives.py").read_bytes()
    header=("from wire import Predicate, choose, parse_rows\nfrom layout import Hybrid, InternPool\n"
            "from row_storage import CompleteRows, tag_hit\nfrom routes import previous\n\n")
    funcs=parts(R86 / "pushdown/study.py",("make","widths","image","classify","lookup"))
    modules["placement.py"]=(header+funcs).encode()
    return old.build_zip(modules)


def fixture():
    bank=gzip.decompress((R86/"external/inputs.json.gz").read_bytes())
    # Freeze all 99 included histories in the original normalized order. No selection by outcome.
    data=json.loads(bank)
    body=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
    return gzip.compress(body,mtime=0)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    for name,payload in (("runtime.zip",runtime()),("sessions.json.gz",fixture())):
        dest=HERE/name
        if args.verify:
            if payload!=dest.read_bytes():
                raise ValueError(name)
        else:
            dest.write_bytes(payload)
