"""Registered CPU encoding comparison and fully matched concurrent WAL experiment."""
import argparse
from itertools import permutations
import platform
import sqlite3
from statistics import median
from time import perf_counter_ns,process_time_ns

from guard import HERE,writer
import measure as live
from online import batches,codec,panels

MODES=("raw","tagged","off","guard")


def cpu_orders():
    cyclic=[MODES[i:]+MODES[:i] for i in range(len(MODES))]
    return cyclic+[order[::-1] for order in cyclic]+cyclic


def encode_panel(name,events):
    encoder=writer(name)
    return sum(len(encoder.append(*event)) for event in events)


def cpu(events):
    samples={name:[] for name in MODES}
    for mode in MODES:
        encode_panel(mode,events)
    for order in cpu_orders():
        for name in order:
            wall=perf_counter_ns()
            used=process_time_ns()
            size=sum(encode_panel(name,events) for _ in range(48))
            cpu_end=process_time_ns()
            wall_end=perf_counter_ns()
            samples[name].append(dict(wall_ns=wall_end-wall,cpu_ns=cpu_end-used,reps=48,bytes=size))
    return samples


def describe_cpu(samples):
    out={}
    for name,runs in samples.items():
        assert len(runs)==12 and len({r["bytes"] for r in runs})==1
        out[name]={}
        for clock in ("wall","cpu"):
            vals=[round(r[clock+"_ns"]/r["reps"]/1e6,5) for r in runs]
            out[name][clock+"_ms"]=dict(median=median(vals),blocks=vals)
        out[name]["payload"]=runs[0]["bytes"]//48
    assert len({out[k]["payload"] for k in ("off","guard","tagged")})==1
    return out


def database_run(name,events,packets):
    original=live.OnlineEncoder
    # Identical WAL harness and querying; switch only the encoder factory. The hook
    # is restricted to this process and restored after each joined writer/reader run.
    original_here=live.HERE
    try:
        live.OnlineEncoder=lambda mode:writer(name)
        live.HERE=HERE
        volume,timings=live.measure("raw" if name=="raw" else "tagged",events,packets)
    finally:
        live.OnlineEncoder=original
        live.HERE=original_here
    return dict(mode=name,volume=volume,timings=timings)


def wal(events,packets):
    out=[]
    for mode in ("raw","tagged","guard"):
        database_run(mode,events[:4],packets[:4])
    for order in permutations(("raw","tagged","guard")):
        for mode in order:
            out.append(database_run(mode,events,packets))
    return out


def describe_wal(rows):
    out={}
    for name in ("raw","tagged","guard"):
        entries=[r for r in rows if r["mode"]==name]
        assert len(entries)==6
        timings=[r["timings"] for r in entries]
        commits=[c for t in timings for c in t["commits"]]
        reads=[p for t in timings for p in t["reads"]]
        totals=[round(t["elapsed_ns"]/1e6,3) for t in timings]
        v=entries[0]["volume"]
        keys=("wal_bytes","frames","main_bytes","source_bytes","payload_bytes","rows_hash","marked")
        assert all(all(r["volume"][k]==v[k] for k in keys) for r in entries)
        assert all(q==[i+1,i+1,min(i+2,len(t["reads"]))] for t in timings for i,q in enumerate(t["snapshot_counts"]))
        out[name]=dict(total_ms=totals,median_total_ms=median(totals),prep_us=live.times_us([b-a for a,b,_ in commits]),
                       commit_us=live.times_us([c-a for a,_,c in commits]),volumes={k:v[k] for k in keys},
                       all_us=live.times_us([b-a for p in reads for a,b in p[::2]]),
                       point_us=live.times_us([b-a for p in reads for a,b in p[1::2]]),
                       os_total_bytes=[r["volume"]["os_writes_total"] for r in entries])
    assert out["tagged"]["volumes"]==out["guard"]["volumes"]
    return out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    samples=codec.read(HERE/"samples.json.gz") if args.verify else {"cpu":{},"wal":{}}
    results={"cpu":{},"wal":{}}
    for label,streams in panels():
        events,packets=batches(streams,8,-1 if label=="topics" else 0)
        if not args.verify:
            samples["cpu"][label]=cpu(events)
        results["cpu"][label]=describe_cpu(samples["cpu"][label])
        print("cpu",label,{k:r["wall_ms"]["median"] for k,r in results["cpu"][label].items()},flush=True)
        if label=="swe-agent":
            continue
        if not args.verify:
            samples["wal"][label]=wal(events,packets)
        results["wal"][label]=describe_wal(samples["wal"][label])
        print("wal",label,{k:r["median_total_ms"] for k,r in results["wal"][label].items()},flush=True)
    codec.save(HERE/"results.json",results,args.verify)
    if not args.verify:
        codec.save(HERE/"samples.json.gz",samples,False)
        codec.save(HERE/"environment.json",dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                  os=platform.platform(),cpu_orders=cpu_orders(),wal_orders=list(permutations(("raw","tagged","guard")))),False)
