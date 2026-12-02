"""One-step retention planning from seen observations. All downstream labels are hidden."""
import argparse
import gzip
import itertools
import json
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import evaluate as base


def successor_cost(window, copied, split, weight):
    events = window["events"] + [copied]
    phases = list(window["blocks"])
    appended = 1 << (len(events)-1)
    if split:
        phases.append(appended)
    else:
        phases[-1] |= appended
    _, prices, fixed, rules = base.requirements((events, phases[-1], phases[:-1]), ordered=False)
    rents = base.mask_prices(prices)
    feasible = [m for m in range(len(rents)) if base.protects(m,rules)]
    # For each possible current mask P find min_Q rent(Q)+movement(P,Q).
    # In the reverse direction a missing bit in P pays for every Q containing that bit.
    values = [base.INF] * len(rents)
    common = fixed + weight*copied[0]
    for m in feasible:
        values[m] = rents[m] + common
    for i, price in enumerate(prices):
        bit = 1 << i
        for start in range(0,len(rents),2*bit):
            for lo in range(start,start+bit):
                hi = lo + bit
                absent,present = values[lo],values[hi]
                values[lo] = min(absent,present+weight*price)
                values[hi] = min(present,absent)
    if len(rents) <= 64:
        for old in range(len(rents)):
            expected = min(rents[m]+weight*rents[m & ~old]+common for m in feasible)
            base.check(values[old]==expected,"reverse-transform control")
    return values, len(rents)


def forecasts(window, valid, neutral):
    reference = window["events"][-4:]
    averages = dict.fromkeys(valid,0)
    pin = 1 << (len(window["blocks"])-1)
    states = 0
    for width, observed in reference:
        # Original path IDs are unsigned anonymized integers. Placeholders cannot collide.
        files = list(range(-1,-width-1,-1)) if neutral else observed
        for split in (False,True):
            costs,n = successor_cost(window,(width,files),split,4)
            states += n
            for m in valid:
                averages[m] += costs[(m | pin) & (n-1)]
    return averages, 2*len(reference), states


def interval(ds):
    rng = random.Random(820207)
    draws = sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
    return dict(mean=statistics.mean(ds),ci=[base.quantile(draws,.025),base.quantile(draws,.975)],
                improved=sum(x<0 for x in ds),worse=sum(x>0 for x in ds))


def run(verify):
    reference = json.loads(gzip.decompress((HERE.parent/"decisions.json.gz").read_bytes()))
    all_rows, report, timing = {}, {}, {}
    for run_id in ("3","4"):
        by_task, totals = defaultdict(list), defaultdict(Counter)
        cpu, work = Counter(), Counter()
        for sid, records in itertools.groupby(base.windows(run_id), lambda w:w["session"]):
            uid=run_id+"/"+sid
            history=[]
            last=dict.fromkeys(("Projected","Neutral","Grace"),0)
            marks=0
            aggregate=Counter()
            for t, w in enumerate(records):
                task=w["task"]
                step=base.prepare(w)
                valid=step["valid"]
                pin=1 << len(step["prices"])
                rents=base.mask_prices(step["prices"])
                saved={}
                row=reference[uid]["policies"]["4"][t]
                for name in ("Myopic","Offline","StickyMinRent"):
                    m,r,a=row[name]
                    saved[name]=[m,r,a]
                for name in last:
                    t0=time.process_time_ns()
                    old=last[name]
                    def immediate(m):
                        return step["current"]+rents[m]+4*(step["new"]+rents[m & ~old])
                    if name=="Grace":
                        target=min(valid,key=lambda m:(immediate(m),rents[m],m))
                        proposed=(old & (pin-1)) & ~target
                        keep=proposed & ~marks
                        marks=proposed
                        m=target | keep
                        base.check(m in valid,"monotone protection")
                    else:
                        costs,nscenarios,nstates=forecasts(w,valid,neutral=name=="Neutral")
                        m=min(valid,key=lambda m:(nscenarios*immediate(m)+costs[m],immediate(m),rents[m],m))
                        work[name+"_scenarios"]+=nscenarios
                        work[name+"_possible_masks"]+=nstates
                    a=step["new"]+rents[m & ~old]
                    r=step["current"]+rents[m]
                    last[name]=m | pin
                    saved[name]=[last[name],r,a]
                    cpu[name]+=time.process_time_ns()-t0
                for name,(m,r,a) in saved.items():
                    aggregate[name]+=r+4*a
                    totals[name].update(dict(rent=r,admission=a,cost=r+4*a))
                history.append(saved)
            by_task[task].append((len(history),aggregate))
            all_rows[uid]=history
        diffs={}
        for name,control in (("Projected","Myopic"),("Neutral","Myopic"),("Grace","Myopic"),
                             ("Projected","Neutral"),("Projected","Offline")):
            ds=[sum(v[name]-v[control] for _,v in sessions)/sum(n for n,_ in sessions)
                for sessions in by_task.values()]
            diffs[name+"-"+control]=interval(ds)
        report[run_id]=dict(aggregate=totals,contrasts=diffs,work=work,tasks=len(by_task))
        timing[run_id]=cpu
    def save(name,data):
        path=HERE/name
        buf=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
        if verify:
            existing=gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes()
            base.check(buf==existing,name)
        else:
            path.write_bytes(gzip.compress(buf,mtime=0) if path.suffix==".gz" else buf)
    save("decisions.json.gz",all_rows)
    save("results.json",report)
    if not verify:
        save("cpu_ns.json",timing)
    for k,v in report.items():
        print(k,{p:c["cost"] for p,c in v["aggregate"].items()},v["contrasts"],v["work"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
