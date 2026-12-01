"""Rebuild past-only rankings from each entire prefix without the scoring or policy classes."""
from collections import Counter
import gzip
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent


def read(name):
    p=HERE/name
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


if __name__=="__main__":
    traces=read("events.json.gz")
    forecasts=read("predictions.json.gz")
    scored={(r["issue"],r["actor"],r["at"]):r for r in read("scored.json.gz")["switches"]}
    metrics=Counter()
    searches=("search_dir","find_file")
    for trace,answers in zip(traces,forecasts,strict=True):
        events=trace["events"]
        for i,(target,answer) in enumerate(zip(events,answers,strict=True)):
            past=events[i-1::-1] if i else []
            visits=list(dict.fromkeys(e[1] for e in past if e[0] in ("open","window")))
            anchor=visits[0] if visits else None
            mru=visits[1:]
            latest=next((e[1] for e in past if e[0] in searches),[])
            candidates=[p for p in latest if p!=anchor]
            first=list(dict.fromkeys(candidates+mru))
            gated=first if past and past[0][0] in searches else mru
            assert answer["previous"]==anchor
            assert answer["mru"]==mru and answer["immediate"]==gated and answer["search_first"]==first
            metrics["prefixes"]+=1
            if target[0]!="open" or anchor is None or target[1]==anchor:
                continue
            row=scored[trace["issue"],trace["actor"],i]
            metrics["n"]+=1
            for name,ids in (("mru",mru),("immediate",gated),("search_first",first)):
                rank=ids.index(target[1])+1 if target[1] in ids else 0
                assert rank==row["rank"][name]
                metrics[name] += rank==1
    ref=read("results.json")
    assert metrics["n"]==len(scored)==ref["panels"]["all"]["n"]
    for k in ("mru","immediate","search_first"):
        assert ref["panels"]["all"]["methods"][k]["hit1"]==metrics[k]
    print(dict(metrics))
