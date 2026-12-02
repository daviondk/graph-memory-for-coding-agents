"""Verify R82 with its SHA-256 inventory and independent stdlib checks (default / --verify).

--full also runs the published verifiers, optionally checking public sources online.
Use --full --offline to stay local. --manifest atomically writes a new inventory.
No verification mode runs model inference or collects a new timing sample.
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
from importlib.util import find_spec
import json
from math import ceil, isclose
import os
from pathlib import Path
from random import Random
import re
from shutil import which
from statistics import mean, median
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent
EXP=ROOT.parent
MANIFEST=ROOT/"release_sha256.json"
SOURCES={"3":"next_read_external","4":"next_read_replication"}


def require(ok,where):
    if not ok:
        raise ValueError(f"Verification failed: {where}")


def read(name):
    p=ROOT/name
    raw=p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix==".gz" else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def pins(base,items):
    for path,sha in items.items():
        require(digest(base/path)==sha,base/path)


def inventory():
    files={}
    for here,folders,names in os.walk(ROOT):
        folders[:]=[f for f in folders if f not in {"__pycache__",".pytest_cache",".git"} and
                    not f.startswith((".capture-",".draft-",".llama-"))]
        for name in names:
            p=Path(here)/name
            if p==MANIFEST or name==".progress.jsonl" or p.suffix in {".pyc",".pyo",".tmp"}:
                continue
            files[p.relative_to(ROOT).as_posix()]=digest(p)
    return files


def check_manifest():
    archived,live=read(MANIFEST),inventory()
    changes=[k for k in sorted(live.keys()|archived.keys()) if live.get(k)!=archived.get(k)]
    require(not changes,("missing, changed or unexpected files",changes))
    print(len(archived),"SHA-256 digests verified",flush=True)


def number(actual,published,where):
    require(isclose(actual,published,rel_tol=1e-12,abs_tol=1e-12),(where,actual,published))


def interval(ds,seed,style="lower"):
    rng=Random(seed)
    samples=sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
    if style=="linear":
        def q(p):
            x=(len(samples)-1)*p
            return samples[int(x)]+(samples[ceil(x)]-samples[int(x)])*(x-int(x))
        return [q(.025),q(.975)]
    return [samples[int((len(samples)-1)*q) if style=="lower" else ceil(len(samples)*q)-1] for q in (.025,.975)]


def check_interval(actual,expected,where):
    for a,b in zip(actual,expected,strict=True):
        number(a,b,where)


def load_inputs():
    panels={}
    sessions={}
    for run,name in SOURCES.items():
        base=EXP/"graph_memory_round71"/name
        path=base/"episodes.json.gz"
        require(digest(path)==read(base/"source.json")["files"][path.name],path)
        panels[run]=read(path)
        for uid,e in panels[run].items():
            sessions[run+"-"+uid]=run,e["task"],[s[3] for s in e["search"]]
    source=read("replication/source.json")
    pins(ROOT/"replication",source["files"])
    bank=read("replication/events.json.gz")
    roster=read("replication/roster.json.gz")
    require(bank.keys()=={u for u,r in roster.items() if r["status"]=="included"},"Cursor cohort")
    for u,events in bank.items():
        run=roster[u]["run"]
        require([i for i,paths in events]==sorted({i for i,paths in events}),u)
        sessions[run+"-"+u]=run,roster[u]["task"],[paths for i,paths in events]
    return panels,sessions


def stream_answers(sessions):
    for location,runs in (("stream",{"3","4"}),("replication",{"1","2"})):
        frozen=read(location+"/forecasts.json.gz")
        if location=="replication":
            pins(EXP,frozen["inputs"])
        planned=frozen["rows"]
        expected={k:v for k,v in sessions.items() if v[0] in runs}
        require(planned.keys()==expected.keys(),location)
        tiny=read("replication/tiny/forecasts.json.gz") if location=="replication" else None
        if tiny:
            pins(EXP,tiny["inputs"])
        for uid,(run,task,events) in expected.items():
            sums=defaultdict(Fraction)
            last={}
            answers=[]
            for i,paths in enumerate(events):
                require(paths and len(paths)==len(set(paths)),uid)
                for pos,p in enumerate(paths):
                    sums[p]+=Fraction(1,len(paths))
                    last[p]=i,-pos
                answers.append(sorted(sums,key=lambda p:(sums[p],last[p]),reverse=True)[:3])
            row=planned[uid]
            require(row["run"]==run and row["task"]==task and all(v==answers for v in row["answers"].values()),uid)
            if tiny:
                pin=sha256(json.dumps(answers,separators=(",",":")).encode()).hexdigest()
                require(set(row["index_digests"].values())=={pin} and set(tiny["rows"][uid]["digests"].values())=={pin},uid)
    print("Every returned top three reconstructed from original rational votes and order",flush=True)


def stream_costs(sessions,directory,prefix="",tiny=False):
    loc=directory+"/"
    cntfile="audit.json.gz" if directory in {"stream/indexed","stream/tiny"} else "counts.json.gz"
    counts=read(loc+prefix+cntfile)
    clock=read(loc+prefix+"times.json.gz")
    report=read(loc+prefix+"results.json")
    require(clock["rows"].keys()==counts.keys(),directory)
    for run,stats in report.items():
        queries=Counter()
        costs=defaultdict(Counter)
        sizes=Counter()
        for uid,c in counts.items():
            if c["run"]!=run:
                continue
            _,task,events=sessions[uid]
            require(task==c["task"] and len(events)==c.get("queries",c.get("events")),uid)
            queries[task]+=len(events)
            sizes.update(map(len,events))
            time=clock["rows"][uid]
            blocks=20 if tiny else (24 if directory=="stream/indexed" or prefix=="indexed-" else 12)
            require(set(time["blocks_ns"])==set(stats["plans"]) and time["repeats"]>0,uid)
            for name,ns in time["blocks_ns"].items():
                require(len(ns)==blocks and min(ns)>0,(uid,name))
                costs[task][name]+=median(ns)/time["repeats"]/1000
        ordered=sorted(t for t,n in queries.items() if n)
        task_costs={m:[costs[t][m]/queries[t] for t in ordered] for m in stats["plans"]}
        require(sum(queries.values())==stats["queries"] and sum(k*v for k,v in sizes.items())==stats["mentions"] and
                len(ordered)==stats.get("tasks",stats.get("active_tasks")),(directory,run))
        for m,r in stats["plans"].items():
            value=r.get("us_per_query",r.get("us_per_query_task_mean"))
            number(mean(task_costs[m]),value,(directory,run,m))
        if tiny:
            changes=stats["contrasts"]
            primary="TinyInt-HeapInt"
            for label,group in stats["width_groups"].items():
                pred=(lambda w:w>16) if label=="wide" else (lambda w:720720%w!=0)
                subset={str(w):n for w,n in sizes.items() if pred(w)}
                require(subset==group["widths"] and sum(subset.values())==group["events"] and
                        sum(int(w)*n for w,n in subset.items())==group["mentions"],(directory,run,label))
        elif "frontier_minus_global" in stats:
            changes={"Frontier-Global":stats["frontier_minus_global"],"Global-Replay":stats["global_minus_replay"]}
            primary="Frontier-Global"
        else:
            changes={"Frontier-"+m:v for m,v in stats["frontier_minus"].items()}
            primary="Frontier-IndexedHeap" if "Frontier-IndexedHeap" in changes else "Frontier-Global"
        for name,r in changes.items():
            if name=="interaction":
                ds=[a-b-c+d for a,b,c,d in zip(*(task_costs[m] for m in ("TinyInt","HeapInt","TinyFraction","HeapFraction")))]
            else:
                left,right=name.split("-")
                ds=[a-b for a,b in zip(task_costs[left],task_costs[right])]
            number(mean(ds),r["delta_us"],(directory,run,name))
            if name==primary:
                check_interval(interval(ds,clock["bootstrap_seed"]),r["ci_us"],(directory,run,name))
                print(f"{directory}/{prefix or 'primary'} {run} {name} {mean(ds):+.3f} us/query",flush=True)


def retention():
    rows=read("retention/decisions.json.gz")
    ahead=read("retention/lookahead/decisions.json.gz")
    require(rows.keys()==ahead.keys(),"retention/lookahead")
    main=read("retention/results.json")
    alt=read("retention/lookahead/results.json")
    for run in SOURCES:
        totals=defaultdict(lambda:defaultdict(Counter))
        task_count=Counter()
        cost=defaultdict(Counter)
        for uid,r in rows.items():
            if uid.split("/")[0]!=run:
                continue
            task=r["task"]
            task_count[task]+=len(ahead[uid])
            for fee,records in list(r["policies"].items())+[("forecast",ahead[uid])]:
                price=4 if fee=="forecast" else int(fee)
                require(len(records)==len(ahead[uid]),uid)
                for j,step in enumerate(records):
                    for m,(mask,rent,admitted) in step.items():
                        require(0<mask and 0<=admitted<=rent,(uid,j,m))
                        weighted=rent+price*admitted
                        totals[fee][m].update(rent=rent,admission=admitted,cost=weighted)
                        if fee=="forecast":
                            if m in ("Myopic","Offline","StickyMinRent"):
                                require(step[m]==r["policies"]["4"][j][m],(uid,m))
                        if fee=="4" or (fee=="forecast" and m not in ("Myopic","Offline","StickyMinRent")):
                            cost[task][m]+=weighted
        for fee,tot in totals.items():
            expected=alt[run]["aggregate"] if fee=="forecast" else main[run]["weights"][fee]
            require(tot==expected,(run,fee))
        for group in (main[run]["primary_and_secondary"],alt[run]["contrasts"]):
            for name,r in group.items():
                a,b=name.split("-")
                ds=[(cost[t][a]-cost[t][b])/v for t,v in task_count.items()]
                number(mean(ds),r["mean"],(run,name))
                if name in ("Myopic-StickyMinRent","Projected-Myopic"):
                    check_interval(interval(ds,820207,"linear"),r["ci"],(run,name))
        require(sum(task_count.values())==main[run]["counts"]["searches"],run)
    b=read("retention/bound/results.json")
    for m,amount in b["ranked_queries"].items():
        require(amount==int(m)*(1<<int(m)),m)
    s=b["sqlite"]
    m=s["dimensions"]
    for r in s["results"]:
        require(r["probes"]==(m-r["bits"])*(1<<m) and r["weighted_probes"]==sum(s["weights"][r["bits"]:])*(1<<m),
                ("cache bound",r["bits"]))
    print("Retained and newly admitted units, offline objectives, lookahead and cache-bound probes",flush=True)


def quality(panels):
    pins(EXP,read("quality/seal.json"))
    predictions=read("quality/predictions.json.gz")
    report=read("quality/results.json")
    scored=read("quality/scored.json.gz")
    methods=predictions["methods"]
    require(methods==scored["methods"],"quality methods")
    for run,episodes in panels.items():
        counts=defaultdict(lambda:defaultdict(list))
        forecasts=predictions["runs"][run]
        require(forecasts.keys()==episodes.keys(),run)
        total=0
        for sid,episode in episodes.items():
            f=forecasts[sid]
            by_start={r[0]:r for r in f["rows"]}
            require(set(by_start)=={s for s,*_ in episode["reads"]},sid)
            good=[]
            for start,end,ok,truth in episode["reads"]:
                total+=1
                if end is None or not ok or truth is None:
                    continue
                row=by_start[start]
                heads=[f["ids"][i] for i in row[5]]
                ranks=[]
                for method,code in zip(methods,row[6],strict=True):
                    slate=[] if code==-1 else list(dict.fromkeys([f["ids"][code],*heads]))[:3]
                    pos=slate.index(truth)+1 if truth in slate else 0
                    counts[episode["task"]][method].append(pos)
                    ranks.append(pos)
                good.append([start,*ranks])
            require(good==scored["runs"][run][sid],(run,sid,"address grades"))
        for k in (1,3):
            part=report[run]["all"][str(k)]
            avg={}
            for method,r in part["methods"].items():
                hits=[[0<pos<=k for pos in by[method]] for _,by in sorted(counts.items())]
                avg[method]=[mean(values) for values in hits]
                require(sum(map(len,hits))==r["n"] and sum(map(sum,hits))==r["hits"],(run,method,k))
                number(mean(avg[method]),r["macro"],(run,method,k))
            for name,r in part["reopened_minus"].items():
                ds=[a-b for a,b in zip(avg["Reopened"],avg[name])]
                number(mean(ds),r["delta"],(run,name,k))
        require(total==report[run]["coverage"]["starts"],run)
    print("Both read panels regraded against the original subsequently opened file addresses",flush=True)


def external():
    p=ROOT/"external"
    b=p/"budget"
    pins(p,read(p/"seal.json"))
    pins(b,read(b/"seal.json"))
    labels={k:set(v["goldSessionIds"]) for k,v in read(p/"labels.json.gz").items()}
    ranks=read(p/"predictions.json.gz")
    budget=read(b/"predictions.json.gz")
    r=read(p/"results.json")
    br=read(b/"results.json")
    pr=read(b/"pr-labels.json")
    inputs=read(p/"inputs.json.gz")
    session_ids=[s["id"] for s in inputs["sessions"]]
    require(len(session_ids)==len(set(session_ids))==15,"external source sessions")
    for q in inputs["questions"]:
        uid=q["id"]
        require((uid in pr)==q["question"].lower().startswith("which pr "),uid)
        if uid in pr:
            numbers={int(s) for s in re.findall(r"(?:#|\bPR\s*#?\s*)(\d+)\b",pr[uid]["answer"],re.I)}
            require(sorted(numbers)==pr[uid]["numbers"],uid)
    require(len(labels)==15 and labels.keys()==ranks.keys()==budget.keys() and sum(map(len,labels.values()))==18,"external panel")
    for method,scopes in r["methods"].items():
        for k in (1,5):
            rates=defaultdict(list)
            for uid,arms in ranks.items():
                g=labels[uid]
                cases=[len(set(rank[:k])&g) for rank in arms[method]]
                rates["hit"].append(mean(bool(n) for n in cases))
                rates["all"].append(mean(n==len(g) for n in cases))
                rates["precision"].append(mean(cases)/k)
                rates["recall"].append(mean(cases)/len(g))
            for name,values in rates.items():
                number(mean(values),scopes[str(k)][name],(k,method,name))
    for root,expected,n in ((p,135,2304),(b,90,512)):
        calls=read(root/"calls.json.gz")
        require(len(calls)==expected and all(v["model_input"]==v["request_tokens"]==n and not v["errors"] for v in calls.values()),root)
        for label,record in calls.items():
            uid,iteration,method=label.split("/")
            rep=int(iteration)
            if root==p:
                docs=sorted(session_ids,key=lambda d:sha256(f"820411|{uid}|{rep}|{d}".encode()).hexdigest())
                letters="ABCDEFGHIJKLMNO"
                chosen=list(dict.fromkeys(re.findall("[A-O]",record["text"])+list(letters)))[:5]
                require([docs[letters.index(x)] for x in chosen]==ranks[uid][method][rep],label)
            else:
                choice=budget[uid][method]
                docs=sorted(choice["slate"],key=lambda d:sha256(f"820422|{uid}|{d}".encode()).hexdigest(),reverse=bool(rep))
                match=re.fullmatch(r"([AB])\|(-|#\d{1,4})",record["text"].strip())
                actual_id=docs["AB".index(match[1])] if match else None
                pr_no=int(match[2][1:]) if match and match[2]!="-" else None
                require((actual_id,pr_no)==(choice["choices"][rep],choice["pr"][rep]),label)
    data=br["panels"]["all"]
    paired=[]
    for method,s in data["arms"].items():
        counts=Counter()
        recall=[]
        for uid,arms in budget.items():
            g=labels[uid]
            seq=arms[method]["slate"]
            require(seq[0]==arms["BM25"]["slate"][0] and len(set(seq))==len(seq)==2 and len(arms[method]["choices"])==2,uid)
            got=len(g&set(seq))
            recall.append(got/len(g))
            counts.update(hit2=bool(got),all2=got==len(g),post=sum(z in g for z in arms[method]["choices"]))
            if uid in pr and len(pr[uid]["numbers"])==1:
                counts["pr_responses"]+=len(arms[method]["pr"])
                counts["pr_success"]+=sum(z==pr[uid]["numbers"][0] for z in arms[method]["pr"])
        for key,val in (("hit2",counts["hit2"]/len(budget)),("all2",counts["all2"]/len(budget)),
                        ("hit1",counts["post"]/(2*len(budget))),("recall2",mean(recall)),
                        ("pr_responses",counts["pr_responses"]),("pr_success",counts["pr_success"])):
            number(val,s[key],(method,key))
    for uid,arms in sorted(budget.items()):
        g=labels[uid]
        paired.append(int(g<=set(arms["Link"]["slate"]))-int(g<=set(arms["BM25"]["slate"])))
    primary=data["contrasts"]["Link-BM25/all2"]
    number(mean(paired),primary["delta"],"budget contrast")
    check_interval(interval(paired,820423,"nearest"),primary["ci"],"budget CI")
    print("225 physical model outputs and both retrieval panels independently checked against 18 gold links",flush=True)


def media():
    pdf=(ROOT/"paper/paper.pdf").read_bytes()
    require(pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-1024:],"paper PDF")
    png=(ROOT/"exhibit/decision.png").read_bytes()
    require(png.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in png[-16:],"exhibit screenshot")
    receipt=read("video/verification.json")
    pins(ROOT/"video",receipt["sha256"])
    scenes=read("video/timeline.json")
    names={s["scene"] for s in scenes}
    require(len(scenes)==len(names)==6 and names==set(receipt["states"])==set(receipt["crop_errors"]) and
            scenes[0]["start"]==0 and all(s["end"]>s["start"] for s in scenes) and
            all(a["end"]==b["start"] for a,b in zip(scenes,scenes[1:])),"video scenes")
    require(receipt["full_decode"] and all(v and max(v)<10 for v in receipt["crop_errors"].values()),"video crops")
    require(abs(scenes[-1]["end"]-float(receipt["ffprobe"]["format"]["duration"]))<.08,"video duration")


def science():
    panels,sessions=load_inputs()
    stream_answers(sessions)
    for d,p,t in (("stream","",False),("stream/indexed","",False),("stream/tiny","",True),
                  ("replication","",False),("replication","indexed-",False),("replication/tiny","",True)):
        stream_costs(sessions,d,p,t)
    retention()
    quality(panels)
    external()
    media()


def run_steps(steps):
    for script,*args in steps:
        p=ROOT/script
        print("Checking",script,*args,flush=True)
        proc=subprocess.run([sys.executable,"-B",str(p),*args],cwd=p.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            env={**os.environ,"PYTHONOPTIMIZE":"0","PYTHONIOENCODING":"utf-8"})
        if proc.returncode:
            sys.stderr.buffer.write(proc.stdout[-8000:])
            proc.check_returncode()


def extended(offline):
    steps=[("stream/study.py","--verify"),("stream/indexed/bench.py","--verify"),("stream/tiny/bench.py","--verify"),
           ("retention/evaluate.py","--verify"),("retention/lookahead/forecast.py","--verify"),
           ("retention/bound/cache_boundary.py","--verify"),("retention/audit/check.py",),
           ("quality/grade.py","--verify"),("replication/grade.py","verify"),("replication/grade.py","verify","--indexed"),
           ("replication/tiny/freeze.py","--verify"),("replication/tiny/grade.py","verify")]
    # Each grade verifier rebuilds and checks its predictions and source pins in memory.
    # The independent source audit also recomputes prepare.py's whole raw -> numeric projection.
    if not offline:
        steps.extend([("replication/source_audit.py","--verify"),("external/source.py","--verify")])
    node=which("node")
    if node:
        version=subprocess.check_output([node,"--version"],text=True).strip().lstrip("v")
    if node and int(version.split(".")[0])>=24:
        extra=() if offline else ("--upstream",)
        steps.extend([("external/grade.py","--verify",*extra),("external/budget/grade_budget.py","--verify",*extra)])
    else:
        print("Node 24 unavailable; native TypeScript checks skipped",flush=True)
    edge=any((Path(os.getenv(v,"."))/"Microsoft/Edge/Application/msedge.exe").is_file()
             for v in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA")) or which("microsoft-edge") or which("msedge")
    browser=edge and find_spec("playwright") is not None
    steps.append(("exhibit/check.py",*(("--browser",) if browser else ())))
    if find_spec("fitz") and find_spec("PIL"):
        steps.append(("paper/build.py","--verify"))
    else:
        print("PyMuPDF/Pillow unavailable; PDF content check skipped",flush=True)
    if find_spec("playwright") and find_spec("PIL") and which("ffmpeg") and which("ffprobe"):
        steps.append(("video/record.py","--verify" if browser else "--quick"))
    else:
        print("Optional video tools unavailable; full decode skipped",flush=True)
    run_steps(steps)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--manifest","--write-manifest",dest="create",action="store_true",help="write the release inventory")
    mode.add_argument("--verify",action="store_true",help="verify the inventory and numeric results (default)")
    cli.add_argument("--full",action="store_true",help="also run native checkers and optional media tests")
    cli.add_argument("--offline",action="store_true",help="skip source-server checks in --full mode")
    args=cli.parse_args()
    if args.create and (args.full or args.offline):
        cli.error("--manifest cannot be combined with --full or --offline")
    if args.offline and not args.full:
        cli.error("--offline applies to --full; default verification is already offline")
    if args.create:
        data=(json.dumps(inventory(),sort_keys=True,indent=2)+"\n").encode()
        with tempfile.NamedTemporaryFile(dir=EXP,delete=False) as out:
            path=Path(out.name)
            out.write(data)
        try:
            path.replace(MANIFEST)
        finally:
            path.unlink(missing_ok=True)
        return
    check_manifest()
    science()
    if args.full:
        extended(args.offline)
        check_manifest()


if __name__=="__main__":
    main()
