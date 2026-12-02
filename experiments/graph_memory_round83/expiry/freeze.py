"""Seal all exact ordered path outputs before evaluation; share identical trajectories within each session."""
import argparse
from data import HERE, WINDOWS, bank, fingerprint, load, save
from plans import PLANS, run


def outputs():
    cases,hashes=bank()
    rows={}
    for uid,(panel,task,events) in cases.items():
        by_window={}
        for w in WINDOWS:
            distinct,plans={},{}
            for name,plan in PLANS.items():
                answers=[list(r) for r in run(plan,events,w)]
                token=fingerprint(answers)
                plans[name]=token
                distinct[token]=answers
            by_window[str(w)]=dict(plans=plans,answers=distinct)
        rows[uid]=dict(panel=panel,task=task,windows=by_window)
    return dict(inputs=hashes,rows=rows)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    path=HERE/"forecasts.json.gz"
    data=outputs()
    if args.verify:
        assert data==load(path)
    else:
        save(path,data)
    print(len(data["rows"]),"sessions with five sealed streams per window length")
