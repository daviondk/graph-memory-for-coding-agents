"""Generate and seal rankings and counterfactual witnesses without reading outcome data."""
import argparse
from hashlib import sha256
import time
from pathlib import Path
from policy import EXP, MODES, Ranker
from rank import build_row,read,write

HERE=Path(__file__).resolve().parent
DISPATCH=EXP/"graph_memory_round64/dispatch"
ADMISSION=EXP/"graph_memory_round67/admission"
CODE=EXP/"graph_memory_round65/codenib"

def inputs():
    rows=read(ADMISSION/"oko-inputs.json.gz")
    rows.update({t:read(DISPATCH/(t+"-inputs.json.gz")) for t in ("base4","base06")})
    return rows

def project(q,row,archive):
    ranker=Ranker(row)
    baseline=ranker.all_orders(ranker.full)
    preceding=build_row(q,row)[0]
    assert all(list(v)==preceding[m] for m,v in baseline.items())
    if archive:
        assert all(list(v)==archive[q]["orders"][m] for m,v in baseline.items())
    data=dict(ids=ranker.ids,empty_events=ranker.empty,full_orders=baseline,cutoffs={})
    for k in (5,10):
        policies={}
        for name in ("all_controls","selected_only"):
            mask,proof=ranker.minimize(k,name=="selected_only")
            checks=ranker.verify_contract(mask,k)
            if name=="all_controls":
                assert not checks["order_errors"]
            else:
                assert list(ranker.orders(mask)[1][:k])==list(baseline["path_history"][:k])
            kept=[i for i in range(ranker.n) if mask&(1<<i)]
            policies[name]=dict(kept=kept,orders=ranker.all_orders(mask),proof=proof,contract=checks)
        data["cutoffs"][str(k)]=policies
    return data

def digest(p):
    return sha256(p.read_bytes()).hexdigest()

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    files=[HERE/"policy.py",HERE/"forecast.py",HERE/"PROTOCOL_RU.md",ADMISSION/"oko-inputs.json.gz",EXP/"graph_memory_round63/path_control/rank.py"]
    panels=inputs();runtime={}
    for tag in ("base4","base06","oko1","oko2","oko3"):
        ui=panels[tag]; assert len(ui)==345
        archive=None
        if tag.startswith("base"):
            f=CODE/(tag+"-ranks.json.gz")
            files.extend([f,DISPATCH/(tag+"-inputs.json.gz")])
            archive=read(f)
        start=time.perf_counter()
        predictions={q:project(q,row,archive) for q,row in sorted(ui.items())}
        runtime[tag]=round(time.perf_counter()-start,6)
        path=HERE/(tag+"-ranks.json.gz")
        if args.verify:
            import json
            assert json.loads(json.dumps(predictions))==read(path),tag
        else:
            write(path,predictions)
        files.append(path)
        print(tag,runtime[tag],digest(path),flush=True)
    seal=dict(sha256={p.relative_to(EXP).as_posix():digest(p) for p in files},depths=[5,10],modes=MODES,queries=345,panels=5)
    if args.verify:
        assert read(HERE/"seal.json")==dict(seal,modes=list(MODES))
    else:
        write(HERE/"seal.json",seal)
        write(HERE/"build-times.json",runtime)
