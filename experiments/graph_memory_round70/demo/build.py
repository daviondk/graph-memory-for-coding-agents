"""Build a network-free demonstration from the four previously validated anonymous panels."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
R69=HERE.parents[1]/"graph_memory_round69"


def build():
    definitions=[("swe","SWEContextBench","reachability/swe.json.gz"),("swe-agent","SWE-agent","transfer/swe-agent.json.gz"),
                 ("mimo-a","MiMo · first panel","reachability/mimo.json.gz"),("mimo-b","MiMo · held-out panel","reachability/new-mimo.json.gz")]
    panels={}
    for key,label,path in definitions:
        buf=(R69/path).read_bytes()
        rows=json.loads(gzip.decompress(buf))
        bank={k:v for k,v in sorted(rows.items()) if v}
        assert all(len(seq)<=9 and len(set(v[0] for v in seq))==len(seq) for seq in bank.values())
        assert all(len(set(files))==n==len(files) and n<=20 for seq in bank.values() for _,n,files in seq)
        panels[key]=dict(name=label,total=len(rows),bank=bank,source_sha256=hashlib.sha256(buf).hexdigest())
    raw=json.dumps(panels,ensure_ascii=True,separators=(",",":"))
    assert "<" not in raw
    html=(HERE/"page.tpl").read_text(encoding="utf-8").replace("__EVIDENCE__",raw).replace(
        "__KERNEL__",(HERE/"rank.js").read_text(encoding="utf-8"))
    return html.encode()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    buf=build()
    path=HERE/"pinned-reachability.html"
    if args.verify:
        assert path.read_bytes()==buf
    else:
        path.write_bytes(buf)
    print(len(buf),hashlib.sha256(buf).hexdigest())
