"""Emit complete target-free paired boundary-swap rankings."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
CODE = EXP/"graph_memory_round65/codenib"
DISPATCH = EXP/"graph_memory_round64/dispatch"
OKO = EXP/"graph_memory_round66/oko"
sys.path.insert(0,str(CODE))
from predict import promote
from links import targets
from rank import parts, read, write

METHODS = ("native","carrier","naive","boundary","guard","matched_guard","placebo")

def plan(paths, anchors, events, confirmed, carrier):
    mobile = [i for i in carrier if paths[i] not in anchors]
    eligible = set(mobile[1:])
    incumbents = [i for i in carrier[:5] if i in eligible]
    incumbent = incumbents[-1] if incumbents else None
    challengers = [i for i in carrier[5:] if i in confirmed and i in eligible]
    cochange = {i for history in events for _,_,indices in history for i in indices}
    anchor_tokens = {t for path in anchors for t in parts(path)[1]}
    signatures = {i:(i in cochange, bool(anchor_tokens & parts(paths[i])[1])) for i in mobile}
    supported = [i for i in challengers if any(signatures[i])]
    admitted = supported if incumbent is not None and not any(signatures[incumbent]) else []
    picked = admitted[0] if admitted else None
    substitute = None
    if picked is not None:
        candidates = [i for i in carrier[5:] if i in eligible and i not in confirmed and
                      signatures[i] == signatures[picked] and
                      PurePosixPath(paths[i]).suffix == PurePosixPath(paths[picked]).suffix]
        if candidates:
            pos = {p:j for j,p in enumerate(carrier)}
            substitute = min(candidates,key=lambda i:(abs(pos[i]-pos[picked]),pos[i]))
    def swap(candidate):
        out = carrier.copy()
        if candidate is not None and incumbent is not None:
            a,b = out.index(incumbent),out.index(candidate)
            out[a],out[b] = out[b],out[a]
        return out
    locked = set(carrier)-set(mobile)
    naive,_ = promote(carrier,locked,confirmed,paths)
    orders = dict(native=list(range(len(paths))), carrier=carrier, naive=naive,
                  boundary=swap(challengers[0] if challengers else None), guard=swap(picked),
                  matched_guard=swap(picked if substitute is not None else None), placebo=swap(substitute))
    status = ("no_incumbent" if incumbent is None else "no_challenger" if not challengers
              else "incumbent_supported" if any(signatures[incumbent])
              else "challenger_unsupported" if not admitted else "admitted")
    return dict(orders=orders,incumbent=incumbent,challengers=challengers,admitted=admitted,
                substitute=substitute,status=status,signature={str(i):int(h)*2+int(p) for i,(h,p) in signatures.items()})

def run():
    states = read(HERE/"oko-inputs.json.gz")
    previous = read(OKO/"ranks.json.gz")
    source = read(CODE/"sources.json.gz")
    refs = read(CODE/"source-refs.json.gz")
    codes = {tag:read(CODE/(tag+"-ranks.json.gz")) for tag in ("base4","base06")}
    states.update({tag:read(DISPATCH/(tag+"-inputs.json.gz")) for tag in codes})
    result = {}
    for tag,panel in states.items():
        assert len(panel)==345
        result[tag]={}
        for q,row in panel.items():
            anchors,paths=row["anchors"],row["paths"]
            sid=source["queries"][q]
            edges=targets(refs[sid],anchors[0],row["repo"],paths) if sid in refs else set()
            confirmed={i for i,p in enumerate(paths) if p in edges}
            if tag in codes:
                old=codes[tag][q]
                carrier=old["orders"]["path_history"]
                expected=old["orders"]["path_history_content"]
            else:
                old=previous[int(tag[-1])-1][q]
                carrier=old["native"]
                expected=old["content"]
                assert old["shortlist_hash"]==sha256(json.dumps(paths,ensure_ascii=True).encode()).hexdigest()
            assert set(old["matched"])==confirmed
            treatment=plan(paths,anchors,row["events"],confirmed,carrier)
            assert treatment["orders"]["naive"]==expected
            for order in treatment["orders"].values():
                assert sorted(order)==list(range(len(paths)))
            result[tag][q]=treatment
    return result

def digest(file):
    return sha256(file.read_bytes()).hexdigest()

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    ranks=run()
    dst=HERE/"ranks.json.gz"
    if args.verify:
        assert ranks==read(dst)
    else:
        write(dst,ranks)
    assets=[HERE/n for n in ("PROTOCOL_RU.md","prepare.py","forecast.py","oko-inputs.json.gz","ranks.json.gz")]
    assets += [CODE/n for n in ("links.py","predict.py","sources.json.gz","source-refs.json.gz","base4-ranks.json.gz","base06-ranks.json.gz")]
    assets += [DISPATCH/(t+"-inputs.json.gz") for t in ("base4","base06")]
    assets += [OKO/"ranks.json.gz",EXP/"graph_memory_round63/path_control/rank.py"]
    manifest=dict(sha256={p.relative_to(EXP).as_posix():digest(p) for p in assets},
                  systems=list(sorted(ranks)),tasks=345,methods=METHODS)
    if args.verify:
        assert json.loads(json.dumps(manifest))==read(HERE/"seal.json")
    else:
        write(HERE/"seal.json",manifest)
    print("Predictions",digest(dst))
