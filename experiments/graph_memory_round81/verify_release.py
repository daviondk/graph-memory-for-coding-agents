"""Verify R81 offline. The default scientific checks and SHA-256 inventory use the standard library.

--verify --full additionally runs the archived implementations and local media checks.
All timings come from the sealed measurements. --write-manifest atomically replaces the inventory.
"""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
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
EPISODES = {"3":"next_read_external","4":"next_read_replication"}


def check(ok, label):
    if not ok:
        raise ValueError(f"Verification failed: {label}")


def read(name):
    p = ROOT / name
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == ".gz" else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def pins(directory, values):
    for k,v in values.items():
        check(digest(directory/k)==v, directory/k)


def inventory():
    result = {}
    for base, folders, names in os.walk(ROOT):
        folders[:] = [f for f in folders if f not in {"__pycache__", ".pytest_cache"} and
                      not f.startswith((".capture-", ".draft-"))]
        for name in names:
            p = Path(base)/name
            if p != MANIFEST:
                result[p.relative_to(ROOT).as_posix()] = digest(p)
    return result


def verify_manifest():
    expected, actual = read(MANIFEST), inventory()
    changed = [p for p in sorted(actual.keys() | expected.keys()) if actual.get(p)!=expected.get(p)]
    check(not changed, ("missing, changed or unexpected files",changed))
    print(len(actual),"SHA-256 digests verified",flush=True)


def same(a,b,label):
    if isinstance(a,(list,tuple)):
        check(len(a)==len(b),label)
        for x,y in zip(a,b):
            same(x,y,label)
    elif isinstance(a,(int,float)):
        check(isclose(a,b,abs_tol=1e-12,rel_tol=1e-12),(label,a,b))
    else:
        check(a==b,(label,a,b))


def grouped_delta(data):
    return [mean(v) for _,v in sorted(data.items())]


def interval(d,seed,style="lower"):
    rng=Random(seed)
    vals=sorted(sum(rng.choices(d,k=len(d)))/len(d) for _ in range(10000))
    return [vals[int(q*(len(vals)-1)) if style=="lower" else ceil(q*len(vals))-1] for q in (.025,.975)]


def pcg_interval(d, seed):
    # NumPy PCG64 expanded states for the two published seeds; bounded uint32 draws.
    states={81017:(106649203336191721859695204734795842138,153959777149250991457774763527088721895),
            810117:(293349392566646388141652956176075172340,174865041143218296861225366972402114233)}
    def draws():
        state,inc=states[seed]
        bits64=(1<<64)-1
        while True:
            state=(state*47026247687942121848144207491837523525+inc)% (1<<128)
            xor=(state^(state>>64))&bits64
            rot=state>>122
            result=((xor>>rot)|(xor<<((-rot)%64)))&bits64
            for half in (result&0xffffffff,result>>32):
                product=half*len(d)
                if product% (1<<32) >= (1<<32)%len(d):
                    yield d[product>>32]
    stream=draws()
    vals=sorted(sum(next(stream) for _ in d)/len(d) for _ in range(10000))
    ci=[]
    for q in (.025,.975):
        x=q*(len(vals)-1)
        ci.append(vals[int(x)]+(vals[ceil(x)]-vals[int(x)])*(x-int(x)))
    return ci


def episodes(run):
    root=EXP/"graph_memory_round71"/EPISODES[run]
    check(digest(root/"episodes.json.gz")==read(root/"source.json")["files"]["episodes.json.gz"],run)
    return read(root/"episodes.json.gz")


def cases():
    inputs={}
    for run in EPISODES:
        for sid,s in episodes(run).items():
            ends=sorted(end for _,end,ok,_ in s["reads"] if ok and end is not None)
            for stop in range(1,len(s["search"])+1):
                groups,events=[],[]
                prior=None
                for i,(_,end,_,paths) in enumerate(s["search"][max(0,stop-16):stop]):
                    phase=bisect_left(ends,end)
                    if phase!=prior:
                        groups.append(0)
                    groups[-1]|=1<<i
                    prior=phase
                    events.append((len(paths),paths))
                inputs[f"{run}-{sid}-{stop}"]=run,s["task"],events,groups[-1],groups[:-1]
    selected=read(EXP/"graph_memory_round79/cert/routing/audit.json.gz")["windows"]
    for w in read(EXP/"graph_memory_round75/transfer/roster.json.gz"):
        uid=w["key"]
        if uid in selected:
            inputs[uid]=w["family"],selected[uid]["task_sha256"],w["events"],w["fixed"],w["groups"]
    check(Counter(v[0] for v in inputs.values())=={"3":435,"4":451,"moatless":73,"codestory":7},"protection roster")
    return inputs


def ranking(events,active):
    scale=lcm(*(den for den,_ in events))
    scores,ties=Counter(),{}
    for i,(den,paths) in enumerate(events):
        if active & (1<<i):
            for j,path in enumerate(paths):
                scores[path]+=scale//den
                ties[path]=(i,-j)
    return sorted(scores,key=lambda p:(scores[p],ties[p]),reverse=True)


def masks(mask, groups):
    return [v for i,v in enumerate(groups) if mask & (1<<i)]


def robust(values):
    valid=[v==values[-1] for v in values]
    nominal=sum(valid)
    for m in reversed(range(len(values))):
        valid[m]=valid[m] and all(valid[m|bit] for bit in (1<<i for i in range((len(values)-1).bit_length())) if not m&bit)
    return [m for m,x in enumerate(valid) if x],nominal


def protection(inputs):
    leader,short=[read(f+"/answers.json.gz") for f in ("protect","protect/shortlist")]
    reports=[read(f+"/results.json") for f in ("protect","protect/shortlist")]
    check(leader.keys()==short.keys()==inputs.keys(),"all protection inputs")
    tasks=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    amounts=defaultdict(Counter)
    for uid,(panel,task,events,fixed,groups) in inputs.items():
        l,s=leader[uid],short[uid]
        check((panel,task)==(l["panel"],l["task"])==(s["panel"],s["task"]),uid)
        size=lambda bits:sum(len(paths) for i,(_,paths) in enumerate(events) if bits & (1<<i))
        widths=[size(g) for g in groups]
        check(widths==l["prices"]==s["prices"] and size(fixed)==l["fixed_price"]==s["fixed"],uid)
        orders=[ranking(events,fixed|sum(masks(m,groups)))[:3] for m in range(1<<len(groups))]
        check(s["paths"]==orders[-1] and l["leader"]==orders[-1][0],uid)
        costs=[sum(masks(m,widths)) for m in range(len(orders))]
        for mode,values in (("leader",[o[0] for o in orders]),("set",[frozenset(o) for o in orders]),("ordered",orders)):
            good,nominal=robust(values)
            best=min(costs[m] for m in good)
            if mode=="leader":
                check(l["nominal_ok"]==nominal and l["robust"]==len(good) and l["false_nominal"]==nominal-len(good),uid)
                for name,price in l["price"]["costs"].items():
                    mask=l["price"]["masks"][name]
                    check(mask in good and costs[mask]==price,uid)
                check(best==l["price"]["costs"]["exact"] and min(m.bit_count() for m in good)==l["unit"]["costs"]["exact"],uid)
                tasks[panel]["leader"][task].append(best-min(l["price"]["costs"][x] for x in ("forward","backwards")))
                amounts[panel].update(optimum=best,false_nominal=nominal-len(good),worlds=len(orders))
            else:
                a=s[mode]
                check(a["mask"] in good and costs[a["mask"]]==best==a["minimum"] and len(good)==a["checked_masks"] and
                      a["false_nominal"]==nominal-len(good),uid)
                amounts[panel][mode+"_minimum"]+=best
        tasks[panel]["list"][task].append(s["ordered"]["minimum"]-s["set"]["minimum"])
    for panel,block in tasks.items():
        for n,(mode,key,seed) in enumerate((("leader","delta_mentions",811027),("list","ordered_minus_set",811211))):
            stats=reports[n][panel]
            d=grouped_delta(block[mode])
            same((len(d),mean(d),interval(d,seed)),(stats["tasks"],stats[key],stats["ci"]),(panel,key))
        for key,value in amounts[panel].items():
            same(value,reports[int(key.endswith("_minimum"))][panel]["counts"][key],(panel,key))
    print("966 windows checked against every admissible protection mask for all three contracts",flush=True)


def append_updates(inputs):
    p,c,b=(read(f+"/predictions.json.gz") for f in ("append","append/clock","append/blocks"))
    a=read("append/answers.json.gz")
    audit=read("audit/results.json")
    append_tasks={}
    reports=[read(f+"/results.json") for f in ("append","append/clock","append/blocks")]
    short=read("protect/shortlist/answers.json.gz")
    check(p.keys()==c.keys()==b.keys()==a.keys(),"append forecast coverage")
    for run in EPISODES:
        sums=defaultdict(Counter)
        ds=[defaultdict(list) for _ in reports]
        for uid,row in p.items():
            if row["run"]!=run:
                continue
            prefix,task,events,fixed,groups=inputs[uid]
            head,stop=uid.rsplit("-",1)
            nxt=inputs[f"{head}-{int(stop)+1}"][2]
            check(nxt[:-1]==events and task==row["task"]==c[uid]["task"]==b[uid]["task"] and prefix==run,uid)
            truth=ranking(nxt,(1<<len(nxt))-1)[:3]
            check(truth==a[uid]["truth"],uid)
            active=fixed|sum(masks(short[uid]["set"]["mask"],groups))
            lost=[(i,w,paths) for i,(w,paths) in enumerate(events) if not active & (1<<i)]
            numbers=[len(lost)]+[v for i,w,paths in lost for v in (i,w,len(paths),*paths)]
            blob=sum(max(1,(v.bit_length()+6)//7) for v in numbers) if lost else 0
            check(blob==row["omitted_bytes"]==a[uid]["raw"],uid)
            for name,r in row["arms"].items():
                correct=set(truth)==set(r["tentative"])
                check(correct or r["read"],(uid,name))
                v=Counter(read=r["read"],side=r["header"],raw=blob*r["read"],tentative_correct=correct)
                check(dict(v)==a[uid]["arms"][name],(uid,name))
                sums[name].update(v)
            for name in ("clock","stamped"):
                r=c[uid]
                check(r[name+"_fetch"] or set(r["tentative"])==set(truth),(uid,name))
                sums[name].update(read=r[name+"_fetch"],raw=blob*r[name+"_fetch"],
                                  side=r["header"]+(r["extra"] if name=="stamped" else 0))
            for name,r in b[uid]["arms"].items():
                check(len(r["pages"])==len(set(r["pages"])) and set(r["top"])==set(truth) and
                      0<=r["bytes"]<=b[uid]["full"] and bool(r["bytes"])==bool(r["pages"]),(uid,name))
                sums[name].update(reads=len(r["pages"]),payload=r["bytes"],any=bool(r["pages"]))
            sums["by_run"].update(n=1,headers=b[uid]["header"],naive_errors=set(row["naive"])!=set(truth),
                                  changed_order=b[uid]["arms"]["Threat"]["top"]!=truth,
                                  journal=blob,index=b[uid]["full"]+b[uid]["header"])
            ds[0][task].append(int(row["arms"]["Heavy2"]["read"])-int(row["arms"]["Hash2"]["read"]))
            ds[1][task].append(int(c[uid]["clock_fetch"])-int(row["arms"]["Scalar"]["read"]))
            ds[2][task].append(b[uid]["arms"]["Threat"]["bytes"]-b[uid]["arms"]["StaticMax"]["bytes"])
        for i,(key,seed,arm_key) in enumerate((("delta_read",811433,"arms"),("delta",811511,"arms"),("delta",811615,"methods"))):
            paper=reports[i][run]
            d=grouped_delta(ds[i])
            same((sums["by_run"]["n"],len(d),mean(d),interval(d,seed)),
                 (paper["n"],paper["tasks"],paper[key],paper["ci"]),(run,key))
            for name,metrics in paper[arm_key].items():
                bank=sums["Scalar" if name=="scalar" else name]
                for k,v in metrics.items():
                    same(bank[k],v,(i,run,name,k))
        same(sums["by_run"]["headers"],reports[2][run]["headers"],run)
        same(sums["by_run"]["naive_errors"],reports[0][run]["naive_errors"],run)
        cnt=sums["by_run"]
        append_tasks[run]=set(ds[0])
        audited=dict(changed_order=cnt["changed_order"],full_page_index_bytes=cnt["index"],
                     residual_journal_bytes=cnt["journal"],scalar_bytes=sums["Scalar"]["side"]+sums["Scalar"]["raw"],
                     scalar_journal_reads=sums["Scalar"]["read"],static_bytes=cnt["headers"]+sums["StaticMax"]["payload"],
                     tasks=len(ds[0]),threat_bytes=cnt["headers"]+sums["Threat"]["payload"],
                     threat_page_reads=sums["Threat"]["reads"],transitions=cnt["n"])
        check(audited==audit["archived_appends"]["panels"][run],(run,"audit"))
    same(len(append_tasks["3"]&append_tasks["4"]),audit["archived_appends"]["shared_tasks_run3_run4"],"shared append tasks")
    protection_tasks={}
    for family,expected in audit["archived_protection"]["panels"].items():
        windows=[r for r in inputs.values() if r[0]==family]
        protection_tasks[family]={r[1] for r in windows}
        check(dict(windows=len(windows),tasks=len(protection_tasks[family]),max_events=max(len(r[2]) for r in windows),
                   max_groups=max(len(r[4]) for r in windows))==expected,(family,"audit"))
    same(len(protection_tasks["3"]&protection_tasks["4"]),audit["archived_protection"]["shared_tasks_run3_run4"],"shared protection tasks")
    print(len(a),"append transitions, exact deliveries, charged bytes, page requests and task intervals",flush=True)


def check_reads():
    for f in ("read","read/online"):
        pins(EXP,read(f+"/seal.json"))
    pred,stats=read("read/predictions.json.gz"),read("read/results.json")
    for run,target in pred.items():
        cohorts=episodes(run)
        check(cohorts.keys()==target.keys(),run)
        grouped=defaultdict(lambda:defaultdict(list))
        for sid,ep in cohorts.items():
            p=target[sid]
            check((ep["task"],ep["project"])==(p["task"],p["project"]) and
                  set(p["calls"])=={str(row[0]) for row in ep["reads"]},sid)
            for start,end,ok,gold in ep["reads"]:
                if end is None or not ok or gold is None:
                    continue
                ranks=p["calls"][str(start)]["rank"]
                for method,ranking_ in ranks.items():
                    grouped[ep["task"]][method].append(ranking_.index(gold)+1 if gold in ranking_ else 0)
        for k in (1,3):
            methods=stats[run]["panels"]["all"][str(k)]["methods"]
            values={}
            for method,r in methods.items():
                hits=[[0<v<=k for v in arms[method]] for _,arms in sorted(grouped.items())]
                values[method]=[mean(h) for h in hits]
                same((sum(map(sum,hits)),sum(map(len,hits)),len(hits),mean(values[method])),
                     (r["hits"],r["calls"],r["tasks"],r["task_mean"]),(run,k,method))
            d=[x-y for x,y in zip(values["Correction"],values["Last"])]
            same(mean(d),methods["Correction"]["delta"],(run,k))
            if k==1:
                same(pcg_interval(d,81017),methods["Correction"]["task_ci"],(run,k,"CI"))
    labels={(x["family"],x["uid"]):x["reads"] for x in read(EXP/"graph_memory_round79/write/branches/reads.json.gz")}
    traces=read("read/online/predictions.json.gz")
    result=read("read/online/results.json")
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    check(set(labels)=={(r["family"],r["uid"]) for r in traces},"online labels")
    for r in traces:
        f,uid=r["family"],r["uid"]
        rows={tuple(x["node"]):x for x in r["rows"]}
        calls=defaultdict(list)
        observed={}
        for lab in labels[f,uid]:
            key=tuple(lab["node"])
            p=rows[key]
            check((p["prefix"],p["call"])==(lab["prefix"],lab["call"]) and key not in observed,uid)
            observed[key]=lab["target"]
            if p["call"]:
                calls[p["call"]].append(key)
        unique=observed
        if f=="codestory":
            unique={}
            for keys in calls.values():
                signatures={(rows[k]["prefix"],rows[k]["search_sha"]) for k in keys}
                if len(signatures)==1 and rows[keys[0]]["prefix"] is not None:
                    check(len({observed[k] for k in keys})==1,uid)
                    unique[min(keys)]=observed[min(keys)]
        for pop,obs in (("occurrences",observed),("unique",unique)):
            for key,truth in obs.items():
                for method,order in rows[key]["rank"].items():
                    groups[pop][uid][method].append(order.index(truth)+1 if truth in order else 0)
    for pop,g in groups.items():
        for k in (1,3):
            report=result[pop]["all"]["top"][str(k)]
            vals={}
            for name,r in report["methods"].items():
                hits=[[0<v<=k for v in m[name]] for _,m in sorted(g.items())]
                vals[name]=[mean(x) for x in hits]
                same((sum(map(sum,hits)),sum(map(len,hits)),len(g),mean(vals[name])),
                     (r["hits"],r["reads"],r["tasks"],r["task_mean"]),(pop,k,name))
            d=[x-y for x,y in zip(vals["Leader"],vals["LastError"])]
            paired=report["leader_minus"]["LastError"]
            same((mean(d),sum(v>0 for v in d),sum(v<0 for v in d)),
                 (paired["delta"],paired["task_wins"],paired["task_losses"]),(pop,k))
            if pop=="unique" and k==1:
                same(pcg_interval(d,810117),paired["ci"],(pop,k,"CI"))
    print("Both read archives and both branch populations rejoined to original address labels",flush=True)


def sql_results():
    audit=read("sql/audit.json.gz")["cases"]
    times=read("sql/times.json.gz")
    result=read("sql/results.json")
    old=read(EXP/"graph_memory_round80/margin/answers.json.gz")
    roster=read(EXP/"graph_memory_round75/transfer/roster.json.gz")
    panels=defaultdict(list)
    check(set(audit)==set(times["ns"])==set(times["keys"]),"SQL windows")
    for window in roster:
        uid="short-"+window["key"]
        if uid not in audit:
            continue
        r=audit[uid]
        events,fixed,groups=(window[k] for k in ("events","fixed","groups"))
        base=ranking(events,fixed|sum(groups))
        leader=base[0]
        costs=dict.fromkeys(base[1:])
        for retained in range(1<<len(groups)):
            active=fixed|sum(masks(retained,groups))
            order=ranking(events, active)
            for rival in order:
                if rival==leader:
                    break
                price=len(groups)-retained.bit_count()
                if costs[rival] is None or price<costs[rival]:
                    costs[rival]=price
        check(leader==old[uid]["leader"] and costs=={int(k):v for k,v in old[uid]["costs"].items()},uid)
        same((len(costs),sum(v is not None for v in costs.values()),1<<len(groups)),(r["rivals"],r["reachable"],r["worlds"]),uid)
        counts=times["calls"][uid]
        check(1<=counts<=16 and all(len(v)==10 and min(v)>0 for v in times["ns"][uid].values()) and
              len(times["cold_ns"][uid])==5,uid)
        micros={m:median(ns)/(1000*counts) for m,ns in times["ns"][uid].items()}
        micros["ColdBuild"]=median(times["cold_ns"][uid])/1000
        for subset in ("all","g_le_4" if len(groups)<=4 else "g_gt_4"):
            panels[r["family"],subset].append((uid,micros))
    for (family,panel),items in panels.items():
        rows=[vals for _,vals in sorted(items)]
        r=result[family][panel]
        same(len(rows),r["tasks"],(family,panel))
        for mode,stat in r["times_us"].items():
            vals=sorted(x[mode] for x in rows)
            same((mean(vals),median(vals),vals[ceil(.95*len(vals))-1]),(stat["mean"],stat["p50"],stat["p95"]),(family,panel,mode))
        for contrast,stat in r["paired_us"].items():
            a,b=contrast.split("-")
            d=[x[a]-x[b] for x in rows]
            same((mean(d),sum(v<0 for v in d),sum(v>0 for v in d)),(stat["mean"],stat["wins"],stat["losses"]),contrast)
            if panel=="all" and contrast=="PrefixSQL-LeaderWorldsSQL":
                same(interval(d,813172,"nearest"),stat["ci95"],(family,contrast))
    check(sum(v["rivals"] for v in audit.values())==2294 and len(audit)==80,"complete SQL panel")
    print("80 SQL windows, 2,294 rival minima and saved calibrated timing panels verified",flush=True)


def transfer():
    pins(EXP,read("transfer/seal.json"))
    raw=read("transfer/predictions.json.gz")["rows"]
    report=read("transfer/results.json")
    scores={r["id"]:r for r in read("transfer/scores.json.gz")}
    truth={sha256(r["id"].encode()).hexdigest()[:16]:set(r["gold"])
           for r in read(EXP/"graph_memory_round74/official/observed.json.gz")}
    check(set(scores)==set(truth)=={r["id"] for r in raw} and len(raw)==111,"transfer roster")
    for panel,r in report["panels"].items():
        amounts=defaultdict(Counter)
        pool=Counter()
        groups=defaultdict(list)
        for row in raw:
            uid=row["id"]
            p=row["panels"][panel]
            g=truth[uid]
            pool.update(candidate_positions=len(p["pool"]),pool_oracle=bool(set(p["pool"])&g),pool_gold=len(set(p["pool"])&g))
            for name,sequence in p["arms"].items():
                matches=[i for i,path in enumerate(sequence,1) if path in g]
                rank=min(matches,default=0)
                vals=[int(rank==1),int(bool(matches)),6//rank if rank else 0,len(matches),len(sequence)]
                check(len(sequence)==len(set(sequence))==row["slots"] and vals==scores[uid]["panels"][panel][name],(uid,panel,name))
                amounts[name].update(dict(zip(("hit1","hit3","rr","found","slots"),vals)))
            groups[row["repo"]].append(int(bool(set(p["arms"]["Cover"])&g))-int(bool(set(p["arms"]["Frequency"])&g)))
        for name,c in amounts.items():
            check(all(r["arms"][name][k]==c[k] for k in ("hit1","hit3","found","slots")),name)
            same(c["rr"]/(6*len(raw)),r["arms"][name]["mrr3"],name)
        check(all(r["read_counts"][k]==v for k,v in pool.items()),panel)
        paired=r["contrasts"]["Cover-Frequency"]
        d=[v for block in groups.values() for v in block]
        same((mean(d),d.count(1),d.count(-1)),(paired["delta"],paired["win"],paired["loss"]),panel)
        if panel=="card":
            rng=Random(810417)
            bins=[(sum(vals),len(vals)) for _,vals in sorted(groups.items())]
            boot=[]
            for _ in range(10000):
                selected=rng.choices(bins,k=len(bins))
                boot.append(sum(s for s,n in selected)/sum(n for s,n in selected))
            boot.sort()
            same([boot[249],boot[9749]],paired["ci95"],"transfer primary repo CI")
    check(len(groups)==90 and sum(map(len,truth.values()))==173,"transfer labels")
    print("111 official transfer targets, 90 repositories, both candidate pools and project interval",flush=True)


def benchmark():
    pins(EXP,read("benchmark/seal.json"))
    pred=read("benchmark/predictions.json.gz")
    raw=read("benchmark/observed.json.gz")
    report=read("benchmark/results.json")
    scored={r["id"]:r for r in read("benchmark/scores.json.gz")}
    groups=defaultdict(list)
    paircounts=Counter()
    for p in pred:
        uid,repo=p["id"],p["repo"]
        pairs=raw[repo][uid]
        check(set(pairs)==set(map(str,p["replicates"])),uid)
        check(p["arms"]["Link"]==any(set(p["paths"])&set(d["paths"]) for d,_ in groups[repo]
                  if d["idx"]<p["idx"] and d["date"]<p["date"]),uid)
        good=[b for b in pairs.values() if None not in b.values()]
        check(good and all(set(b)=={"ON","OFF"} and set(b.values())<={0,1} for b in good),uid)
        for b in good:
            paircounts["both_"+str(b["ON"]) if b["ON"]==b["OFF"] else ("on_only" if b["ON"] else "off_only")]+=1
        local={m:[b["ON" if on else "OFF"] for b in good] for m,on in p["arms"].items()}
        check(scored[uid]["outcomes"]==local,uid)
        groups[repo].append((p,local))
    paircounts["published_pairs"]=sum(paircounts.values())
    check(paircounts==report["pairs"] and len(pred)==25 and len(scored)==25 and paircounts.total()==74,"paired Kimi roster")
    for repo in ["all",*groups]:
        panels=[v for name,v in sorted(groups.items()) if repo=="all" or name==repo]
        rows=sum(panels,[])
        result=report["scopes"][repo]
        for method,r in result["arms"].items():
            hits=[t[method] for _,t in rows]
            same((sum(p["arms"][method] for p,_ in rows),sum(map(sum,hits)),sum(map(len,hits)),mean(map(mean,hits))),
                 (r["on_tasks"],r["pair_hits"],r["pairs"],r["task_mean"]),(repo,method))
        for method in ("Hash","Strength","Late","AlwaysON","AlwaysOFF"):
            ds=[[mean(t["Link"])-mean(t[method]) for _,t in block] for block in panels]
            d=sum(ds,[])
            contrast=result["contrasts"]["Link-"+method]
            same((mean(d),sum(v>0 for v in d),sum(v<0 for v in d)),(contrast["delta"],contrast["wins"],contrast["losses"]),method)
            if method=="Hash":
                rng=Random(810711)
                boot=sorted(sum(sum(rng.choices(block,k=len(block))) for block in ds)/len(d) for _ in range(10000))
                same((boot[249],boot[9749]),contrast["ci"],repo)
    print("25 Kimi tasks, 37 matched ON/OFF pairs and within-repository routing intervals",flush=True)


def page_ablation():
    rows=read("append/blocks/ablation/predictions.json.gz")
    base=read("append/blocks/predictions.json.gz")
    result=read("append/blocks/ablation/results.json")
    check(rows.keys()==base.keys(),"page-order ablation coverage")
    for run,r in result.items():
        tasks=defaultdict(list)
        sums=defaultdict(Counter)
        for uid,row in rows.items():
            if row["run"]!=run:
                continue
            costs={}
            for name in r["methods"]:
                arm=row["arms"].get(name,row["arms"]["OfflineOrder"])
                order=arm["pages"]
                top=base[uid]["arms"]["Threat"]["top"]
                check(set(top)==set(arm["top"]) and len(order)==len(set(order)),(uid,name))
                payload=sum(row["sizes"][j] for j in order)
                check(payload==arm["bytes"],(uid,name))
                paid=name=="OfflineCharged" or (name=="OfflineLazy" and order)
                fee=len(bytes.fromhex(row["sidecar"])) if paid else 0
                costs[name]=row["header"]+payload+fee
                sums[name].update(bytes=costs[name],payload=payload,header=row["header"],side=fee,
                                  reads=len(order),immediate=not order)
            tasks[row["task"]].append(costs["Threat"]-costs["OfflineOrder"])
        check(sums==r["methods"],run)
        d=grouped_delta(tasks)
        paired=r["pairs"]["Threat-OfflineOrder"]
        same((mean(d),interval(d,811721)),(paired["delta"],paired["ci"]),run)
    print("Precomputed page order, sidecar charges and query-time selection checked",flush=True)


def media(inputs):
    pdf=(ROOT/"paper/paper.pdf").read_bytes()
    check(pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-1024:],"paper")
    for name in ("leader-en","shortlist-en"):
        png=(ROOT/f"exhibit/{name}.png").read_bytes()
        check(png.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in png[-16:],name)
    r=read("video/verification.json")
    pins(ROOT/"video",r["sha256"])
    scenes=read("video/timeline.json")
    check(len(scenes)==7 and [s["scene"] for s in scenes]==["endpoints","counterexample","protect_leader","membership",
          "order","keep_g2","protect_order"] and scenes[0]["start"]==0 and
          all(s["end"]>s["start"] for s in scenes) and all(a["end"]==b["start"] for a,b in zip(scenes,scenes[1:])),"video timeline")
    check(r["full_decode"] and set(r["states"])==set(r["crop_errors"])=={s["scene"] for s in scenes} and
          all(len(x)==5 and max(x)<10 for x in r["crop_errors"].values()),"video crops")
    for v in r["states"].values():
        _,_,events,fixed,groups=inputs[v["id"]]
        active=fixed|sum(masks(int(v["retained"]),groups))
        check([str(p) for p in ranking(events,active)[:3]]==v["archive_files"],v["id"])
        count=sum(len(paths) for i,(_,paths) in enumerate(events) if (sum(masks(int(v["protected"]),groups))) & (1<<i))
        same(count,v["price_mentions"],v["id"])
    print("Paper, bilingual exhibit images and seven recorded archive states verified",flush=True)


def extended():
    steps=[("protect/study.py","--verify"),("protect/shortlist/study_lists.py","--verify"),
           ("append/predict.py","--verify"),("append/grade.py","--verify"),
           ("append/clock/predict_clock.py","--verify"),("append/clock/grade_clock.py","--verify"),
           ("append/blocks/predict_pages.py","--verify"),("append/blocks/grade_pages.py","--verify"),
           ("append/blocks/ablation/grade_ablation.py","--verify"),("audit/check.py","--verify"),
           ("read/verify.py",),("read/online/verify_online.py",),("sql/study.py","--verify"),
           ("transfer/verify.py",),("benchmark/verify.py",),("paper/build.py","--verify")]
    edge=any((Path(os.getenv(v,"."))/"Microsoft/Edge/Application/msedge.exe").is_file()
             for v in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA")) or which("microsoft-edge") or which("msedge")
    with_browser=bool(edge and find_spec("playwright"))
    steps.append(("exhibit/smoke.py","--verify",*(("--browser",) if with_browser else ())))
    steps.append(("video/record.py","--verify" if with_browser else "--quick"))
    for script,*args in steps:
        p=ROOT/script
        print("Checking",script,*args,flush=True)
        process=subprocess.run([sys.executable,"-B",str(p),*args],cwd=p.parent,
                env={**os.environ,"PYTHONOPTIMIZE":"0"},stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if process.returncode:
            sys.stderr.buffer.write(process.stdout[-8000:])
            process.check_returncode()


def science():
    inputs=cases()
    protection(inputs)
    append_updates(inputs)
    page_ablation()
    check_reads()
    sql_results()
    transfer()
    benchmark()
    media(inputs)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write-manifest",action="store_true")
    mode.add_argument("--verify",action="store_true")
    parser.add_argument("--full",action="store_true",help="also run original offline verifiers")
    args=parser.parse_args()
    if args.full and not args.verify:
        parser.error("--full requires --verify")
    if args.write_manifest:
        with tempfile.NamedTemporaryFile(dir=EXP,delete=False) as out:
            tmp=Path(out.name)
            out.write((json.dumps(inventory(),sort_keys=True,indent=2)+"\n").encode())
        try:
            tmp.replace(MANIFEST)
        finally:
            tmp.unlink(missing_ok=True)
        return
    verify_manifest()
    science()
    if args.full:
        extended()
        verify_manifest()


if __name__=="__main__":
    main()
