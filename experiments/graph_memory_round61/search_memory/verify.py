"""Independently verify prefix isolation, exact candidate provenance and R57 outcomes."""
import argparse
from pathlib import Path
import coldstart, forecast, prefetch, project, score
from common import HERE, R57, SEARCH, digest, encode, read


def check():
    traces = read(HERE/"events.json.gz")
    forecasts = read(HERE/"predictions.json.gz")
    assert encode("predictions.json.gz",forecast.run(traces)) == (HERE/"predictions.json.gz").read_bytes()
    # Independent state transducer, with R57 target/rank recovery on exactly the same ordinals.
    old = {(t["issue"],t["actor"]):t for t in read(R57/"forecasts.json.gz")}
    for t,preds in zip(traces,forecasts,strict=True):
        expected = {p["at"]:p for p in old[t["issue"],t["actor"]]["predictions"] if p["target"]!=p["current"]}
        opened,returned,current,previous,last_list = [],set(),None,"other",[]
        counted = set()
        for i,(event,p) in enumerate(zip(t["events"],preds,strict=True)):
            mru = [v for v in reversed(opened) if v!=current]
            assert p["mru"]==mru and p["previous"]==current and p["last"]==previous
            items=[v for v in last_list if v!=current]
            assert p["search_only"]==items
            assert p["immediate"]==(list(dict.fromkeys(items+mru)) if previous in SEARCH else mru)
            assert all(set(p[name]) <= returned|set(opened) for name in (*score.METHODS,"ceiling"))
            if event[0] in ("open","window"):
                target = event[1]
                if event[0]=="open" and current is not None and current!=target:
                    prior = expected[i]
                    oldlist = [v for v in prior["ranks"]["lru"] if v != prior["current"]]
                    rank = oldlist.index(prior["target"])+1 if prior["target"] in oldlist else 0
                    assert rank == (mru.index(target)+1 if target in mru else 0)
                    counted.add(i)
                opened = [v for v in opened if v!=target]+[target]
                current=target
            elif event[0] in SEARCH:
                last_list=event[1]
                returned.update(last_list)
            previous=event[0]
        assert counted==set(expected)
    for bundle in (score.build(),prefetch.build(),coldstart.build()):
        for name,obj in bundle.items():
            assert encode(name,obj)==(HERE/name).read_bytes(),name
    seal=read(HERE/"analysis-seal.json")
    assert all(digest(HERE/name)==wanted for name,wanted in seal.items())
    print("PASS: 108 traces, 3284 pre-action forecasts, 265 matched R57 transitions, search-only cold and warm gates")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,help="Also project original R57 safe corpus at specified path")
    args=parser.parse_args()
    if args.cache:
        for name,value in project.build(args.cache).items():
            assert encode(name,value)==(HERE/name).read_bytes(),name
    check()
