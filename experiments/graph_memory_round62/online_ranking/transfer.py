"""Apply a single constant weight selected on the development repositories."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import fmean

HERE=Path(__file__).resolve().parent
DIGEST="e972bfa74d9268171953e32ae3c1c9c44a62b8f3ddf08cc7665c397fe91e78c4"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    digest=sha256((HERE/"TRANSFER_CONTROL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    assert digest==DIGEST
    previous=json.loads((HERE/"development-results.json").read_bytes())["B"]["all"]["equal_projects"]
    priority=("blend50","blend25","blend75","anchor8","graph")
    fixed=max(priority,key=lambda m:previous[m]["recall"])
    fresh=json.loads((HERE/"fresh-results.json").read_bytes())
    summary=dict(protocol=digest,training_weights={m:previous[m]["recall"] for m in priority},chosen=fixed,panels={})
    for mode,cases in fresh.items():
        group=cases["rank_panel"]
        differences=[r["metrics"]["adaptive"]["recall"]-r["metrics"][fixed]["recall"]
                     for r in group["projects"].values() if r]
        pooled=group["pooled"]["metrics"]
        summary["panels"][mode]=dict(project_delta=fmean(differences),
                   pooled_delta=pooled["adaptive"]["recall"]-pooled[fixed]["recall"],
                   project_win=sum(d>0 for d in differences),project_tie=sum(d==0 for d in differences),
                   project_loss=sum(d<0 for d in differences))
    p=HERE/"transfer.json"
    if args.verify:
        assert json.loads(p.read_bytes())==summary
    else:
        p.write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print(summary)


if __name__=="__main__":
    main()
