"""Count how often changing the history scale can change the observed Recall."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from statistics import fmean

HERE=Path(__file__).resolve().parent


def summarize(rows):
    counts=Counter()
    oracle=[]
    for r in rows:
        rec=[v[0] for v in r["metrics"]]
        orders=r["orders"]
        oracle.append(max(rec))
        counts["q"]+=1
        counts["no_previous_label_for_anchor"]+=int(r["prior_labels"][1]==0)
        counts["parent_rankings_differ"]+=int(orders[0]!=orders[4])
        counts["candidate_recalls_differ"]+=int(min(rec)!=max(rec))
        counts["choice_differs_global"]+=int(r["choice"]!=r["global_choice"])
        counts["choice_changes_rank_vs_global"]+=int(orders[r["choice"]]!=orders[r["global_choice"]])
        d=rec[r["choice"]]-rec[0]
        counts["adaptive_wins"]+=int(d>0)
        counts["adaptive_losses"]+=int(d<0)
    return dict(counts=counts,hindsight_ceiling=fmean(oracle) if rows else None)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    tag="fresh" if args.fresh else "development"
    raw=json.loads(gzip.decompress((HERE/f"{tag}-rows.json.gz").read_bytes()))
    out={m:summarize([r for c in d.values() for r in c["rows"] if r["measured"]]) for m,d in raw["cases"].items()}
    dst=HERE/f"{tag}-diagnostics.json"
    if args.verify:
        assert json.loads(dst.read_bytes())==out
    else:
        dst.write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
    print(out)


if __name__=="__main__":
    main()
