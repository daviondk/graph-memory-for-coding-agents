"""Verify the frozen sample schedule, all timings, and deterministic branch accounting."""
from operators import HERE,PROJECTED
from base import read

def percentile(values,p):
    values=sorted(values)
    i,j=divmod((len(values)-1)*p,1)
    i=int(i)
    return (values[i]+j*(values[min(i+1,len(values)-1)]-values[i]))/1000


def main():
    raw=read(HERE/"times.json.gz")
    report=read(HERE/"timing.json")
    verified=read(HERE/"verified.json")
    original=read(PROJECTED/"times.json.gz")
    for p,r in raw.items():
        assert r["order"]==original[p]["classify"]["order"] and len(r["order"])==256
        for arm,samples in r["ns"].items():
            assert len(samples)==6 and all(len(run)==256 and all(v>0 for v in run) for run in samples)
            timing=report["panels"][p]["queries"][arm]
            assert timing["count"]==1536
            assert timing["p50_us"]==percentile(sum(samples,[]),.5)
            assert timing["p95_us"]==percentile(sum(samples,[]),.95)
        for strat,series in verified[p]["rankings_in_schedule"].items():
            for free,record in series.items():
                assert record["exhaustive"]==record["requests"]*(1<<int(free))
                assert record["dispatch"]==record["exhaustive" if int(free)<=3 else "canonical"]
    syn=read(HERE/"synthetic.json")
    for row in syn["rows"]:
        assert row["free"]==16-row["mask"].bit_count()
        assert row["algorithms"]["exhaustive"]["rankings"]==(1<<row["free"])
    print("Both schedules, all 18,432 latency samples, branch totals, and synthetic mask densities verified.")


if __name__=="__main__":
    main()
