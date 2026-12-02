"""Use only completed stable-address observations from the independently frozen R69 cohort."""
import argparse
from bank import HERE,project,read,save
from evaluate import panel


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    base=HERE.parent/"external"
    traces=read(base/"observations.json.gz")
    ledger={}
    for trace,info in traces.items():
        events=[(when,paths) for when,kind,paths in info["events"] if kind=="search"]
        assert all(t2>t1 for (t1,_),(t2,_) in zip(events,events[1:]))
        ledger[trace]=project(events)
    res=panel(ledger)
    save(HERE/"new-mimo.json.gz",ledger,args.verify)
    save(HERE/"transfer-results.json",res,args.verify)
    print("traces",len(ledger),"with_search",sum(bool(v) for v in ledger.values()),res["w16-k3"])
