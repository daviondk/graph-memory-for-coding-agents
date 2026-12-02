"""Verify R80 from archived data. --verify uses only the standard library and this repository.

--verify --full additionally uses local snapshots, NumPy, psutil, PyMuPDF and localhost.
The optional video verifier uses Edge, Playwright, Pillow and FFmpeg. Scientific timings,
model inference and the original Docker judge are not rerun.
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
from importlib.util import find_spec
import json
from math import ceil, isclose, lcm
import os
from pathlib import Path
from random import Random
from shutil import which
from statistics import mean, median
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
EXP = ROOT.parent
MANIFEST = ROOT / "release_sha256.json"


def require(ok, label):
    if not ok:
        raise ValueError(f"Verification failed: {label}")


def read(path):
    path = ROOT / path
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def digest(data):
    return sha256(data).hexdigest()


def pins(directory, hashes):
    for name, value in hashes.items():
        require(digest((directory/name).read_bytes()) == value, directory/name)


def inventory():
    result = {}
    for directory, folders, names in os.walk(ROOT):
        folders[:] = [f for f in folders if f not in {"__pycache__", ".pytest_cache"} and
                     not f.startswith((".capture-", ".draft-"))]
        for name in names:
            path = Path(directory)/name
            if path != MANIFEST:
                result[path.relative_to(ROOT).as_posix()] = digest(path.read_bytes())
    return result


def check_manifest():
    expected, actual = read(MANIFEST), inventory()
    delta = [k for k in sorted(actual.keys() | expected.keys()) if expected.get(k) != actual.get(k)]
    require(not delta, ("missing, changed or unexpected files", delta))
    print(f"{len(actual)} SHA-256 file digests verified")


def quantile(values, q):
    return sorted(values)[ceil(q*len(values))-1]


def stats(values):
    return dict(mean=mean(values), p50=median(values), p95=quantile(values,.95))


def paired_bootstrap(values,seed):
    rng=Random(seed)
    return sorted(sum(rng.choices(values,k=len(values)))/len(values) for _ in range(5000))


def interval(sample):
    return [quantile(sample,.025),quantile(sample,.975)]


def same(actual, expected, label):
    for k, v in actual.items():
        require(isclose(v, expected[k], rel_tol=1e-12, abs_tol=1e-12), (label,k,v,expected[k]))


def cost(mask, widths):
    if mask is None:
        return None
    require(0 < mask < 1<<len(widths), "group mask bounds")
    return sum(v for i,v in enumerate(widths) if mask & (1<<i))


def grouped(rows, long=False):
    panels = defaultdict(list)
    for uid,r in rows.items():
        panels[r["panel"]+"/"+r["family"]].append(uid)
        if long and r["panel"]=="natural" and r["events"]>=10:
            panels["natural-long/"+r["family"]].append(uid)
    return panels


def us(row, n):
    require(len(row)==n and min(row)>0, "positive timed repetitions")
    return median(row)/1000


def short_worlds(units, prices):
    """Enumerate every short counterfactual using votes and the recorded newest-event tiebreak."""
    archive = read(EXP/"graph_memory_round75/transfer/roster.json.gz")
    seen = set()
    for w in archive:
        uid = "short-"+w["key"]
        if uid not in units:
            continue
        seen.add(uid)
        events, groups = w["events"], w["groups"]
        widths = [sum(len(paths) for i,(_,paths) in enumerate(events) if g & (1<<i)) for g in groups]
        require(widths==prices[uid]["widths"], uid)
        scale = lcm(*(width for width,_ in events))
        possible = defaultdict(list)
        leader = units[uid]["leader"]
        for mask in range(1<<len(groups)):
            active = w["fixed"]
            for j,g in enumerate(groups):
                if not mask & (1<<j):
                    active |= g
            votes,last = Counter(),{}
            for i,(width,paths) in enumerate(events):
                if active & (1<<i):
                    for j,p in enumerate(paths):
                        votes[p] += scale//width
                        last[p] = (i,-j)
            ranking = sorted(votes,key=lambda p:(votes[p],last[p]),reverse=True)
            if not mask:
                require(ranking[0]==leader and set(map(str,ranking[1:]))==set(units[uid]["costs"]),uid)
            for p in ranking:
                if p==leader:
                    break
                possible[str(p)].append((mask.bit_count(),cost(mask,widths)))
        for p,minimum in units[uid]["costs"].items():
            opts = possible[p]
            row = prices[uid]["files"][p]
            require(min((k for k,c in opts),default=None)==minimum and
                    min((c for k,c in opts),default=None)==row["costs"]["Budget"] and
                    min((c for k,c in opts if k==minimum),default=None)==row["best_at_min_count"],(uid,p))
    require(len(seen)==80,"short-window enumeration coverage")


def check_margins():
    units, prices = read("margin/answers.json.gz"), read("margin/priced/answers.json.gz")
    require(len(units)==176 and set(units)==set(prices),"unit and priced panels")
    short_worlds(units,prices)
    for uid,r in units.items():
        p=prices[uid]
        require(p["leader"]==r["leader"] and set(p["files"])==set(r["costs"]),uid)
        finite=[v for v in r["costs"].values() if v is not None]
        require(min(finite,default=None)==r["min_withdrawals"] and len(r["costs"])+1==r["paths"],uid)
        for arm,wits in r["witnesses"].items():
            require({k:None if m is None else m.bit_count() for k,m in wits.items()}==r["costs"],(uid,arm))
        for path,entry in p["files"].items():
            c={k:cost(m,p["widths"]) for k,m in entry["masks"].items()}
            require(c==entry["costs"] and c["Budget"]==c["Bound"] and
                    entry["masks"]["Unit"]==r["witnesses"]["Packed"][path],(uid,path))
    ustat,pstat=read("margin/results.json"),read("margin/priced/results.json")
    ut,pt=read("margin/times.json.gz")["ns"],read("margin/priced/times.json.gz")["ns"]
    require(set(ut)==set(pt)==set(units),"timed margins")
    for panel,ids in grouped(units,True).items():
        u,p=ustat[panel],pstat[panel]
        require(u["n"]==p["tasks"]==len(ids) and u["rivals"]==p["pairs"]==sum(len(units[i]["costs"]) for i in ids),panel)
        require(Counter(str(units[i]["min_withdrawals"] or "unreachable") for i in ids)==u["radius"],panel)
        rows=[e for i in ids for e in prices[i]["files"].values() if e["costs"]["Budget"] is not None]
        require(len(rows)==p["reachable"] and sum(e["costs"]["Unit"]>e["costs"]["Budget"] for e in rows)==p["suboptimal_unit"],panel)
        for arm,report in u["methods_us"].items():
            same(stats([us(ut[i][arm],8 if units[i]["groups"]<=8 else 6) for i in ids]),report,(panel,arm))
        for arm,report in p["times_us"].items():
            same(stats([us(pt[i][arm],6) for i in ids]),report,(panel,arm))
        delta=[(median(ut[i]["Packed"])-median(ut[i]["Conditional"]))/1000 for i in ids]
        same(dict(mean=mean(delta),faster=sum(v<0 for v in delta)),u["paired_us"],panel)
        if panel=="short/moatless":
            require(interval(paired_bootstrap(delta,803301))==u["paired_us"]["ci"],"unit primary CI")
    sparse=read("margin/sparse/audit.json.gz")
    raw=read("margin/sparse/times.json.gz")["raw"]
    require(len(sparse)==208 and set(sparse)==set(raw) and units.keys()<=sparse.keys(),"sparse cases")
    for i,r in units.items():
        values=sorted((int(k),v) for k,v in r["costs"].items())
        require(digest(json.dumps(values).encode())==sparse[i]["answer_sha256"],i)
    reports=read("margin/sparse/results.json")
    for label,ids in grouped(sparse).items():
        rep=reports[label]
        require(rep["n"]==len(ids) and rep["tie_checks"]==sum(sparse[i]["retained_tag_comparisons"] for i in ids),label)
        med={}
        for m,res in rep["methods"].items():
            med[m]=[us(raw[i][m]["ns"],6) for i in ids]
            values=stats(med[m])
            values["peak_p95_bytes"]=quantile([raw[i][m]["bytes"] for i in ids],.95)
            same(values,res,(label,m))
        delta=[a-b for a,b in zip(med["Sparse"],med["Packed"])]
        same(dict(mean=mean(delta),wins=sum(v<0 for v in delta)),rep["sparse_minus_packed"],label)
        if label in ("short/moatless","synthetic/2048"):
            delta=[(median(raw[i]["Sparse"]["ns"])-median(raw[i]["Packed"]["ns"]))/1000 for i in ids]
            require(interval(paired_bootstrap(delta,803617))==rep["sparse_minus_packed"]["ci"],(label,"sparse CI"))
    print("Margins: unit witnesses, 80 exhaustive short windows, weighted and sparse primary measurements")


def check_phases():
    folder=ROOT/"margin/priced/phases"
    rows,times,summary=read(folder/"answers.json.gz"),read(folder/"times.json.gz")["ns"],read(folder/"summary.json")
    require(len(rows)==886 and set(rows)==set(times),"phase windows")
    for run,rep in summary.items():
        counts=Counter()
        samples=defaultdict(lambda:defaultdict(list))
        reach,affected=set(),set()
        pair_counts=defaultdict(Counter)
        for uid,row in rows.items():
            if row["run"]!=run:
                continue
            task,data=row["task"],row["data"]
            counts.update({"windows":1,"multi_windows":int(row["multi"])})
            for method,ns in times[uid].items():
                samples[task][method].append(us(ns,6))
            for rival,mask,u,lb,opt,at_k,*masks in data["pairs"]:
                counts["rivals"]+=1
                require(cost(mask,data["prices"])==u and all(cost(m,data["prices"])==opt for m in masks),(uid,rival))
                if opt is None:
                    require(u is None and at_k is None and lb is None,(uid,rival))
                    continue
                require(lb<=opt<=at_k<=u,(uid,rival))
                reach.add(task)
                pair_counts[task]["reachable"]+=1
                pair_counts[task]["suboptimal"]+=u>opt
                if u>opt:
                    affected.add(task)
                scope="multi" if row["multi"] else "single"
                counts.update({"reachable":1,"reachable_"+scope:1,"certified":int(lb==u),
                    "strict_count":int(at_k>opt),"unit_subopt":int(u>opt),"unit_subopt_"+scope:int(u>opt)})
        require(+counts==Counter(rep["counts"]) and len(samples)==rep["tasks"] and
                len(reach)==rep["distinct_reachable_tasks"] and len(affected)==rep["affected_tasks"],run)
        for method,r in rep["time_us"].items():
            values=[mean(s[method]) for s in samples.values()]
            same(dict(mean=mean(values),p95=quantile(values,.95)),r,(run,method))
        rng=Random(803513)
        tasks=sorted(samples)
        pairs=[(pair_counts[t]["suboptimal"],pair_counts[t]["reachable"]) for t in tasks]
        boot=[]
        for _ in range(5000):
            numer,denom=map(sum,zip(*rng.choices(pairs,k=len(tasks))))
            if denom:
                boot.append(numer/denom)
        require(interval(boot)==rep["ci"],(run,"repository-trajectory task blocks"))
    require([239326631330592,2,20,8,16,20,5,5,5] in rows["4-a36f6233e0f21a65ba05-6"]["data"]["pairs"],"observed strict counterexample")
    print("Phases: 886 windows, mask prices, logical certificates and per-task latencies")


def check_planner():
    audit,timing,summary=read("planner/audit.json.gz"),read("planner/times.json.gz"),read("planner/summary.json")
    pins(EXP,audit["input_sha256"])
    windows=audit["windows"]
    keys=[tuple(k) for k in timing["keys"]]
    require(keys==sorted((i,s) for i,w in windows.items() for s in w["scenarios"]) and len(keys)==len(timing["ns"])==302,"planner batches")
    groups=defaultdict(list)
    for (uid,sc),series in zip(keys,timing["ns"]):
        require(set(series)==set(timing["methods"]) and len(series)==6,(uid,sc))
        row={m:us(v,12) for m,v in series.items()}
        row["Ideal"]=min(row[m] for m in ("One","All","Relative"))
        groups[windows[uid]["family"],sc].append(row)
    for (family,sc),rows in groups.items():
        rep=summary[family][sc]
        require(rep["tasks"]==len(rows),(family,sc))
        for m,r in rep["times_us"].items():
            same(stats([v[m] for v in rows]),r,(family,sc,m))
        d=[v["Cost"]-v["Route"] for v in rows]
        delta=rep["cost_minus_us"]["Route"]
        same(dict(**stats(d),wins=sum(v<0 for v in d),ties=d.count(0)),delta,(family,sc))
        if (family,sc)==("moatless","last"):
            boot=paired_bootstrap(d,800522)
            require(delta["ci95"]==interval(boot) and delta["upper95"]==quantile(boot,.95),"primary planner CI")
    scenarios=[w["scenarios"][sc] for w in windows.values() for sc in w["scenarios"]]
    require(sum(len(r["paths"]) for r in scenarios)==1471 and sum(r["reachable"] for r in scenarios)==168,"planner requests")
    print("Planner: 302 batches, 21,744 timed calls and primary paired bootstrap")


def check_read():
    pins(EXP,read("read/seal.json"))
    truth=read(EXP/"graph_memory_round79/feedback/strong/gold.json.gz")
    repo={r["id"]:r["repo"].split("/")[-1] for r in read(EXP/"graph_memory_round78/abstain/architecture/order/calendar.json")["rows"]}
    preds=read("read/predictions.json.gz")
    report=read("read/results.json.gz")
    expected={}
    cells=defaultdict(list)
    for q in preds:
        panel,kind,uid,run=(q[k] for k in ("panel","kind","id","run"))
        gold=set(truth[uid][kind])
        if not gold:
            continue
        for arm,extra in q["extra"].items():
            pred=set(q["original"])
            if extra is not None:
                require(extra not in pred,(uid,arm))
                pred.add(extra)
            item=[len(pred&gold),len(pred),len(gold),extra,None if extra is None else extra in gold]
            key=panel,kind,uid,run,arm
            require(key not in expected,key)
            expected[key]=item
            for scope in ("all",repo[uid]):
                cells[panel,kind,scope,arm,run].append(item)
    score_rows=read("read/scores.json.gz")
    require(len(expected)==len(score_rows)==2052 and expected=={tuple(r[:5]):r[5:] for r in score_rows},"all path overlaps")
    visited=0
    for panel,kinds in report["systems"].items():
        for kind,slices in kinds.items():
            for scope,panel_stats in slices.items():
                for arm,stats_arm in panel_stats["arms"].items():
                    f1s=[]
                    added=correct=0
                    for n,s in enumerate(stats_arm["by_run"],1):
                        items=cells[panel,kind,scope,arm,n]
                        require(len(items)==panel_stats["tasks"],(panel,kind,scope,arm,n))
                        tp,np,ng=map(sum,zip(*(r[:3] for r in items)))
                        f1s.append(2*tp/(np+ng))
                        same(dict(TP=tp,FP=np-tp,FN=ng-tp,F1=f1s[-1],P=tp/np if np else 0,R=tp/ng),s,arm)
                        added+=sum(r[3] is not None for r in items)
                        correct+=sum(r[4] is True for r in items)
                        visited+=1
                    require((added,correct)==(stats_arm["added"],stats_arm["correct"]),arm)
                    same(dict(F1=mean(f1s)),stats_arm["mean"],arm)
    require(visited==report["score_cells"]==216,"read score cells")
    print("Read: 2,052 gold-set intersections, 216 score cells and additions")


def check_receipts():
    base=ROOT/"receipts"
    old=EXP/"graph_memory_round74"
    seal=read(base/"seal.json")
    for k,v in seal["inputs_and_prediction_sha256"].items():
        pins(old if "/" in k else base,{k:v})
    predictions=read(base/"predictions.json.gz")["rows"]
    report=read(base/"results.json")
    target=old/"official/observed.json.gz"
    require(digest(target.read_bytes())==report["gold_sha256"],"official receipt judgments")
    truth={digest(r["id"].encode())[:16]:set(r["gold"]) for r in read(target)}
    details=read(base/"scores.json.gz")
    scored={r["id"]:r for r in details}
    require(len(scored)==len(details)==len(predictions)==len(truth)==111 and set(scored)==set(truth),"receipt targets")
    totals=defaultdict(Counter)
    repos=defaultdict(list)
    candidates=0
    for r in predictions:
        uid=r["id"]
        g=truth[uid]
        cell=scored[uid]
        candidates+=len(r["pool"])
        require(cell["gold_count"]==len(g) and cell["repo"]==r["repo"] and set(cell["m"])==set(r["arms"]),uid)
        for m,rank in r["arms"].items():
            require(len(rank)==len(set(rank))<=3,(uid,m))
            if m not in ("four_card_fill","mix_fifo"):
                require(len(rank)==min(3,len(r["pool"])) and set(rank)<=set(r["pool"]),(uid,m,"pool"))
            first=next((i for i,path in enumerate(rank,1) if path in g),0)
            match=len(set(rank)&g)
            hit1,hit3,rr=int(first==1),int(first>0),6//first if first else 0
            require([hit1,hit3,rr,match]==cell["m"][m],(uid,m))
            totals[m].update(hit1=hit1,hit3=hit3,sixth_rr=rr,found=match,slots=len(rank))
        repos[r["repo"]].append(cell["m"]["JointPR"][1]-cell["m"]["JointSum"][1])
    require(report["tasks"]==111 and report["repos"]==len(repos)==90 and
            report["gold"]==sum(map(len,truth.values()))==173 and candidates==report["cost_or_support"]["candidates"],"receipt denominators")
    for m,c in totals.items():
        same(dict(hit1=c["hit1"],hit3=c["hit3"],slots=c["slots"],found=c["found"],
                  file_recall=round(c["found"]/173,12),mrr3=round(c["sixth_rr"]/(6*111),12)),report["arms"][m],m)
    blocks=[(sum(repos[k]),len(repos[k])) for k in sorted(repos)]
    deltas=[v for values in repos.values() for v in values]
    primary=report["joint_pr_minus"]["JointSum"]["hit3"]
    rng=Random(803721)
    boots=[]
    for _ in range(10000):
        diff,n=map(sum,zip(*rng.choices(blocks,k=len(blocks))))
        boots.append(diff/n)
    require(primary["ci95"]==[round(v,12) for v in interval(boots)],"primary Hit@3 repository interval")
    same(dict(delta=round(mean(deltas),12),wins=sum(d>0 for d in deltas),losses=sum(d<0 for d in deltas),
              ties=deltas.count(0)),primary,"JointPR vs JointSum")
    print("Receipts: official path overlap for 111 targets and 90-repository paired bootstrap")


def confidence_draws(n):
    """Uniform indices from NumPy's seed-800911 PCG64 stream, independently in plain Python.

    The seed-expanded initial state and odd stream increment are fixed protocol constants.
    For bounds below 2**32, NumPy consumes the low then high uint32 using multiply-and-reject.
    """
    state=140968021649940051812525336886213102162
    increment=32555097863945960736438360474021124883
    mask64=(1<<64)-1
    while True:
        state=(state*47026247687942121848144207491837523525+increment)&((1<<128)-1)
        xor=(state^(state>>64))&mask64
        rot=state>>122
        bits=((xor>>rot)|(xor<<((-rot)%64)))&mask64
        for half in (bits&0xffffffff,bits>>32):
            product=half*n
            if (product&0xffffffff)>=(1<<32)%n:
                yield product>>32


def percentile_linear(sample,q):
    pos=(len(sample)-1)*q
    lo=int(pos)
    return sample[lo]+(sample[ceil(pos)]-sample[lo])*(pos-lo)


def confidence_selection(family,uid,forecast,reads,unique):
    targets={tuple(r["node"]):r["target"] for r in reads}
    require(len(targets)==len(reads),(uid,"read keys"))
    if unique and family=="codestory":
        by_call=defaultdict(list)
        for k in targets:
            if forecast[k]["call"]:
                by_call[forecast[k]["call"]].append(k)
        filtered={}
        for keys in by_call.values():
            signature={(forecast[k]["prefix"],forecast[k]["search_sha"]) for k in keys}
            if len(signature)==1 and forecast[keys[0]]["prefix"] is not None:
                require(len({targets[k] for k in keys})==1,(uid,"duplicate target"))
                filtered[min(keys)]=targets[min(keys)]
        targets=filtered
    nodes=[k for k in targets if forecast[k]["pool"]]
    token=lambda k:digest(json.dumps([family,uid,*k],separators=(",",":")).encode())
    confidence={m:{} for m in ("Radius","Gap","Hash")}
    for k in nodes:
        r=forecast[k]
        confidence["Radius"][k]=float("inf") if r["radius"] is None else r["radius"]
        confidence["Gap"][k]=float("inf") if r["gap"] is None else Fraction(*r["gap"])
        confidence["Hash"][k]=0
    choices={m:sorted(nodes,key=lambda k:(-conf[k],token(k)))[:(len(nodes)+1)//2] for m,conf in confidence.items()}
    choices.update(LastRadius=choices["Radius"],LastHash=choices["Hash"],LeaderAll=nodes,LastAll=nodes)
    segments=defaultdict(list)
    for k in nodes:
        segments[k[0],forecast[k]["segment"]].append(k)
    for m,cut in (("Radius",1),("Gap",Fraction(1,2))):
        chosen=[]
        for segment in segments.values():
            ordered=sorted(segment,key=lambda k:(forecast[k]["depth"],k))
            chosen.extend(a if confidence[m][a]>cut else b for a,b in zip(ordered[::2],ordered[1::2]))
        choices["Sequential"+m]=chosen
    return targets,choices


def check_confidence():
    base=ROOT/"confidence"
    pins(EXP,read(base/"seal.json"))
    label_file=EXP/"graph_memory_round79/write/branches/reads.json.gz"
    report=read(base/"results.json")
    require(digest(label_file.read_bytes())==report["labels_sha256"],"read labels pin")
    labels={(r["family"],r["uid"]):r["reads"] for r in read(label_file)}
    preds={(r["family"],r["uid"]):{tuple(n["node"]):n for n in r["rows"]} for r in read(base/"predictions.json.gz")}
    require(set(preds)==set(labels) and len(labels)==68 and sum(map(len,labels.values()))==473 and
            sum(map(len,preds.values()))==3298,"tree, read and forecast coverage")
    for mode,cases in read(base/"scores.json.gz").items():
        groups=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
        coverage=defaultdict(Counter)
        for row in cases:
            family,uid=row["family"],row["uid"]
            f=preds[family,uid]
            targets,chosen=confidence_selection(family,uid,f,labels[family,uid],mode=="unique")
            cov=dict(included=len(targets),candidates=len(chosen["LeaderAll"]),
                     unreachable=sum(f[k]["radius"] is None for k in chosen["LeaderAll"]))
            same(cov,row["coverage"],uid)
            for scope in ("all",family):
                coverage[scope].update(cov)
            for m,keys in chosen.items():
                addr="last" if m.startswith("Last") else "leader"
                hits={k:int(f[k][addr]==targets[k]) for k in keys}
                archived={tuple(v[:2]):v[2] for v in row["arms"][m]}
                require(hits==archived and len(keys)==len(hits)==len(row["arms"][m]),(uid,mode,m))
                for scope in ("all",family):
                    if hits:
                        groups[scope][m][uid].extend(hits.values())
        for scope,modes in groups.items():
            panel=report[mode][scope]
            same(coverage[scope],panel["coverage"],(mode,scope))
            macros={}
            for m,by_uid in modes.items():
                macros[m]={uid:mean(values) for uid,values in by_uid.items()}
                n=sum(map(len,by_uid.values()))
                h=sum(map(sum,by_uid.values()))
                same(dict(slots=n,hits=h,tasks=len(by_uid),task_mean=mean(macros[m].values()),micro=h/n),
                     panel["arms"][m],(mode,scope,m))
            for name,r in panel["contrasts"].items():
                a,b=name.split("-")
                require(macros[a].keys()==macros[b].keys(),name)
                d=[macros[a][k]-macros[b][k] for k in sorted(macros[a])]
                same(dict(delta=mean(d),task_plus=sum(v>0 for v in d),task_minus=sum(v<0 for v in d),task_equal=d.count(0)),r,name)
                if mode=="unique" and scope=="all":
                    draws=confidence_draws(len(d))
                    sampled=sorted(sum(d[next(draws)] for _ in d)/len(d) for _ in range(10000))
                    require(all(isclose(percentile_linear(sampled,q),v,abs_tol=1e-12)
                                for q,v in zip((.025,.975),r["ci"])),(name,"paired task confidence interval"))
    print("Confidence: actual read addresses, nine selectors, task-level deltas and four primary-panel intervals")


def check_solver(folder):
    root=ROOT/folder
    pins(root,read(root/"prediction-seal.json"))
    traces,logs,native,summary=[read(root/f) for f in ("trajectories.json.gz","native-logs.json.gz","native-results.json","results.json")]
    require(set(traces)==set(native)==set(logs) and len(traces)==3,folder)
    totals=defaultdict(Counter)
    calls=read(root/"calls.json.gz")
    referenced=set()
    for task,t in traces.items():
        n=native[task]
        hashes={"base":digest(b"")} | {k:digest(x["patch"].encode()) for k,x in t["attempts"].items()}
        require(hashes==n["patches"] and set(hashes.values())==set(logs[task])==set(n["runs"]),task)
        f,p=(set(n["registered"][k]) for k in ("f2p","p2p"))
        require(f and p and not f&p,task)
        for a in t["attempts"].values():
            referenced.add(a["edit"])
            if "locate" in a:
                referenced.add(a["locate"])
        for pr in t["predictions"]:
            for a in pr["arms"].values():
                referenced.add(a["call"])
                ans=calls[a["call"]]["text"]
                require(len(ans)==1 and ans in "ABC" and pr["order"]["ABC".index(ans)]==a["candidate"],(task,ans))
            mech=max(pr["order"],key=lambda k:sum(v for _,v in t["observations"][k]["checks"]))
            require(mech==pr["mechanical"],(task,"mechanical"))
        for key,raw in logs[task].items():
            r=n["runs"][key]
            status={}
            for line in raw.splitlines():
                parts=line.split()
                if len(parts)>=2 and parts[0] in {"PASSED","FAILED","ERROR","SKIPPED","XFAIL","XPASS"}:
                    status[parts[1]]=parts[0]
            passed={k for k,v in status.items() if v=="PASSED"}
            require(digest(raw.encode())==r["log_sha"] and status==r["statuses"] and f|p<=status.keys() and
                    r["resolved"]==(passed==f|p) and r["f2p"]==[len(f&passed),len(f)] and r["p2p"]==[len(p&passed),len(p)],task)
        for method,result in summary["tasks"][task]["arms"].items():
            picks=[row["mechanical"] if method=="mechanical" else row["arms"][method]["candidate"] for row in t["predictions"]]
            require(picks==result["choices"] and len(picks)==6,(task,method))
            runs=[n["runs"][hashes[c]] for c in picks]
            cell=Counter(resolved=sum(x["resolved"] for x in runs),nonempty=sum(hashes[c]!=hashes["base"] for c in picks))
            same(cell,result,(task,method))
            for field in ("f2p","p2p"):
                require([result[field],result[field+"_total"]]==list(map(sum,zip(*(r[field] for r in runs)))),(task,method,field))
            totals[method].update(cell)
    require(referenced==set(calls) and all(c["token_sha"]==k and not c["transport_errors"] for k,c in calls.items()),(folder,"call coverage"))
    audit=read("solver/audit.json")["primary" if folder=="solver" else "anchored"]
    same(dict(physical_model_calls=len(calls),input_tokens=sum(c["n_input"] for c in calls.values()),
              output_tokens=sum(c["n_output"] for c in calls.values()),native_runs=sum(len(t["runs"]) for t in native.values())),audit,folder)
    for m,c in totals.items():
        same(c,summary["arms"][m],(folder,m))
    for m in ("LOG","BAG"):
        diff=(totals["JOIN"]["resolved"]-totals[m]["resolved"])/18
        same(dict(task_mean=diff),summary["contrasts"]["JOIN-"+m],(folder,m))
    print(f"{folder}: patch identities, raw pytest outcomes and 18 deliveries per arm")


def media():
    pdf=(ROOT/"paper/paper.pdf").read_bytes()
    require(pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-1024:],"manuscript PDF")
    for name in ("demo","phases"):
        raw=(ROOT/f"exhibit/{name}.png").read_bytes()
        require(raw.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in raw[-16:],name)
    receipt=ROOT/"video/verification.json"
    if receipt.exists():
        info=read(receipt)
        pins(receipt.parent,info["sha256"])
        scenes=read("video/timeline.json")
        require([r["scene"] for r in scenes]==["initial","overtake","groups","mentions"] and scenes[0]["start"]==0 and
                all(r["end"]>r["start"] for r in scenes) and all(a["end"]==b["start"] for a,b in zip(scenes,scenes[1:])),"recorded timeline")
        states=info["states"]
        require(set(states)==set(info["crop_errors"])=={r["scene"] for r in scenes} and info["full_decode"] and
                max(max(v) for v in info["crop_errors"].values())<10,"video frame validation")
        initial,after,group,priced=(states[k] for k in ("initial","overtake","groups","mentions"))
        require(initial["mask"]==0 and initial["leader_rank"]<initial["rival_rank"] and
                after["mask"]==6 and after["rival_rank"]<after["leader_rank"] and
                (group["mask"],group["minimum"],group["cost"])==(2,1,20) and
                (priced["mask"],priced["minimum"],priced["cost"])==(5,16,16),"video scientific states")


def extended():
    steps=[("margin/study.py","--verify"),("margin/priced/experiment.py","--verify"),
           ("margin/priced/phases/check_phases.py","--verify"),("margin/sparse/bench.py","--verify"),
           ("planner/run.py","--verify"),("planner/diagnostics.py","--verify"),("read/verify.py",),
           ("receipts/verify.py",),("confidence/verify.py",),
           ("solver/verify.py",),("solver/anchor/verify_anchor.py",),
           ("paper/build.py","--verify")]
    edge_files=[Path(os.getenv(var,"."))/"Microsoft/Edge/Application/msedge.exe" for var in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA")]
    edge=any(p.is_file() for p in edge_files) or which("microsoft-edge") or which("msedge")
    browser=("--browser",) if edge and find_spec("playwright") else ()
    steps.append(("exhibit/smoke.py","--verify",*browser))
    if (ROOT/"video/record.py").is_file():
        steps.append(("video/record.py","--verify"))
    for name,*args in steps:
        script=ROOT/name
        print("Checking",name,flush=True)
        proc=subprocess.run([sys.executable,"-B",str(script),*args],cwd=script.parent,
                env={**os.environ,"PYTHONOPTIMIZE":"0"},stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if proc.returncode:
            sys.stderr.buffer.write(proc.stdout[-8000:])
            proc.check_returncode()


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write-manifest",action="store_true")
    mode.add_argument("--verify",action="store_true")
    cli.add_argument("--full",action="store_true",help="also run original offline verifiers")
    args=cli.parse_args()
    if args.full and not args.verify:
        cli.error("--full requires --verify")
    if args.write_manifest:
        with tempfile.NamedTemporaryFile(dir=EXP,delete=False) as out:
            tmp=Path(out.name)
            out.write((json.dumps(inventory(),sort_keys=True,indent=2)+"\n").encode())
        try:
            tmp.replace(MANIFEST)
        finally:
            tmp.unlink(missing_ok=True)
        return
    check_manifest()
    check_margins()
    check_phases()
    check_planner()
    check_read()
    check_receipts()
    check_confidence()
    check_solver("solver")
    check_solver("solver/anchor")
    media()
    if args.full:
        extended()
        check_manifest()


if __name__=="__main__":
    main()
