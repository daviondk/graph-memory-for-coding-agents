"""Create the deterministic offline artifact from the checked-in implementations."""
import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import zipfile

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
OLD=ROUND.parent/"graph_memory_round63"


def assemble():
    files={k:HERE/k for k in ("serve.py","index.html","README.md","evidence.sqlite")}
    files.update({"lib/rank.py":OLD/"path_control"/"rank.py","lib/rank_depth.py":ROUND/"depth"/"rank_depth.py"})
    files.update({"age/"+k:OLD/"demo"/k for k in ("README.md","index.html","demo.py","examples.sqlite")})
    data=BytesIO()
    with zipfile.ZipFile(data,"w") as archive:
        for name,path in sorted(files.items()):
            member=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            member.create_system=3
            member.external_attr=0o100644<<16
            member.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(member,path.read_bytes())
    return data.getvalue()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    file=HERE/"graph-memory-demo.zip"
    data=assemble()
    if args.verify:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print(len(data),sha256(data).hexdigest())
