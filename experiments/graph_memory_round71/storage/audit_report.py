"""Recompute the reported percentiles and paired round-level differences from raw timings."""

import json
from collections import defaultdict
from statistics import median, quantiles
from engine import HERE, PANELS, STREAMS, STRIDE, combine, data, ordering, unpack
from measure import h,save


def metrics(values):
    return median(values),quantiles(values,n=100,method="inclusive")[94]


def main():
    _,windows,_=data(unpack(STREAMS))
    facts=json.loads((HERE/"results.json").read_bytes())
    ctl=json.loads((HERE/"control-results.json").read_bytes())
    assert h(HERE/"times.json.gz")==facts["timing_sha256"]
    assert h(HERE/"control-times.json.gz")==ctl["sha256"]
    original=unpack(HERE/"times.json.gz")["read"]
    raw=unpack(HERE/"control-times.json.gz")
    all_times=defaultdict(list)
    by_round={}
    for is_new,rows in [(False,original),(True,raw)]:
        for record in rows:
            mode=record.get("mode","original")
            assert set(record["windows"])==windows.keys()
            for panel in PANELS:
                v=[dt for wid,dt in zip(record["windows"],record["ns"],strict=True) if windows[wid][0]==panel]
                all_times[mode,panel,record["plan"],record["kind"]].extend(v)
                by_round[mode,panel,record["plan"],record["kind"],record["round"]]=metrics(v)
    for (mode,panel,plan,kind),v in all_times.items():
        tab=facts["query"] if mode=="original" else ctl["stats"][mode]
        p50,p95=metrics(v)
        point=tab[panel][plan][kind]
        assert len(v)==point["n"] and p50==point["p50_ns"] and abs(p95-point["p95_ns"])<1e-5
    sensitivity={}
    for mode in ("autocommit","pinned"):
        sensitivity[mode]={}
        for panel in PANELS:
            ds=[by_round[mode,panel,"raw_replay","bounds",i][1]-by_round[mode,panel,"shared","bounds",i][1] for i in range(7)]
            sensitivity[mode][panel]={"raw_minus_shared_p95_ns":ds,"rounds_raw_slower":sum(d>0 for d in ds)}
    # Different event ordering can give the same projection but different singleton replay.
    def events(first):
        return [[(p,1,j*STRIDE-i) for i,p in enumerate(result)]
                for j,result in enumerate([first,["A","B"]])]
    left=events(["A","B"])
    right=events(["B","A"])
    assert combine(left[0]+left[1])==combine(right[0]+right[1])
    assert ordering(left,1)==("A","B") and ordering(right,1)==("B","A")
    save(HERE/"verification.json",dict(verified_query_cells=len(all_times),
         original_timings=sum(len(x["ns"]) for x in original),control_timings=sum(len(x["ns"]) for x in raw),
         paired_rounds=sensitivity,schema_pages={k:v["bytes"]//4096 for k,v in facts["rows"].items()}))
    print(sensitivity)


if __name__=="__main__":
    main()
