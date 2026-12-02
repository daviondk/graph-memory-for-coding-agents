"""Rebuild or verify the exact study code packaged for the stdlib-only local demo."""
import argparse
import ast
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R84 = EXP/"graph_memory_round84"
R85 = HERE.parent


def build_zip(files):
    buffer = BytesIO()
    with ZipFile(buffer,"w") as archive:
        for name,body in sorted(files.items()):
            info = ZipInfo(name,(2020,1,1,0,0,0))
            info.external_attr = 0o644 << 16
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info,body)
    return buffer.getvalue()


def source():
    paths = [R84/"codec/tagcodec.py",R84/"general/wide.py",R84/"general/server.py",
             R84/"history/plans.py",R85/"admission/cache.py",R85/"placement/row_storage.py",R85/"hybrid/layout.py"]
    files = {p.name:p.read_bytes() for p in paths}
    text = (R84/"general/routes.py").read_text(encoding="utf-8")
    module = ast.parse(text)
    fields = [n for n in module.body if isinstance(n,ast.Assign) and n.targets[0].id=="EXTRA"
              or isinstance(n,ast.ClassDef) and n.name=="Client"]
    assert len(fields)==2
    header = "from collections import Counter\nimport plans as previous\nimport wide\n\n"
    files["routes.py"] = (header+"\n\n".join(ast.get_source_segment(text,n) for n in fields)+"\n").encode()
    text = (R85/"controls/compare.py").read_text(encoding="utf-8")
    obj = next(n for n in ast.parse(text).body if isinstance(n,ast.ClassDef) and n.name=="InternPool")
    header = "from row_storage import RawPool\nfrom cache import integer, take\nfrom routes import previous\n\n"
    files["compare.py"] = (header+ast.get_source_segment(text,obj)+"\n").encode()
    return build_zip(files)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    p = HERE/"study-runtime.zip"
    if args.verify:
        assert p.read_bytes()==source()
    else:
        p.write_bytes(source())
