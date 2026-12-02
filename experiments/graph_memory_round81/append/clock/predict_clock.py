"""Chronological score bounds with and without explicitly stored tail timestamps."""
from pathlib import Path
import argparse
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from predict import fetch, read_summary, save, top, totals, transitions, unpack, varints


def decision(live, tail, bound):
    chosen = top(live)
    if not tail:
        return chosen,True
    if len(chosen)<3:
        return chosen,False
    outside = [(score+tail,max(tag,bound)) for p,(score,tag) in live.items() if p not in chosen]
    return chosen, min(live[p] for p in chosen) > max([(tail,bound),*outside])


def forecast():
    original = fetch(HERE.parent/"predictions.json.gz")
    rows = {}
    for uid,run,task,saved,omitted,headers,next_event in transitions():
        removed = totals(omitted)
        header = headers["Scalar"]
        _,tail = read_summary(header)
        extra = b""
        if removed:
            stamp = max(tag for score,tag in removed.values() if score==tail)
            extra = varints([stamp[0],-stamp[1]])
        # Only decoded metadata and the new event are available to the decision.
        live = totals([*saved,next_event])
        round_end = (next_event[0]-1,0)
        stamps = list(unpack(extra))
        stamped = (stamps[0],-stamps[1]) if stamps else round_end
        assert stamped <= round_end
        tentative,clock = decision(live,tail,round_end)
        selected,precise = decision(live,tail,stamped)
        scalar = original[uid]["arms"]["Scalar"]
        assert tentative==selected==scalar["tentative"]
        assert (scalar["read"] or clock) and (not clock or precise)
        assert len(header)==scalar["header"]
        rows[uid]=dict(task=task,run=run,tentative=tentative, clock_fetch=not clock, stamped_fetch=not precise,
                       header=len(header),extra=len(extra))
    return rows


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    save("clock/predictions.json.gz",forecast(),args.verify)
