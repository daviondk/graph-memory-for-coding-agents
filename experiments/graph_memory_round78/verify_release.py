"""Seal and verify the R78 scientific release offline; replay published data without new timings or model calls."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import importlib.util
import json
from math import isclose
import os
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parent
REPO=EXP.parent
MANIFEST=HERE/"artifact-digests.json"
PROGRESS=REPO/"docs/progress-report-r78.md"
R76=EXP/"graph_memory_round76"
R77=EXP/"graph_memory_round77"
# Reuse tested inventory, streaming file hashes and Markdown link checks. These functions
# take their release root from module globals; isolate the exported R77 module in this process.
spec=importlib.util.spec_from_file_location("r78_inventory",R77/"verify_release.py")
utils=importlib.util.module_from_spec(spec)
sys.dont_write_bytecode=True
spec.loader.exec_module(utils)
utils.HERE,utils.MANIFEST,utils.PROGRESS=HERE,MANIFEST,PROGRESS
digest,need,inventory=utils.digest,utils.need,utils.inventory

LOCAL=(
    ("conflicts/study.py","conflicts/summary.json"),
    ("incremental/study.py","incremental/summary.json"),
    ("incremental/ablation/check.py","incremental/ablation/summary.json"),
    ("incremental/deferred/check.py","incremental/deferred/summary.json"),
    ("incremental/observed/check.py","incremental/observed/summary.json"),
    ("abstain/forecast.py","abstain/prediction_manifest.json"),
    ("abstain/study.py","abstain/results.json"),
    ("abstain/architecture/predict.py","abstain/architecture/prediction_manifest.json"),
    ("abstain/architecture/grade.py","abstain/architecture/results.json"),
    ("abstain/architecture/order/forecast_order.py","abstain/architecture/order/prediction_manifest.json"),
    ("abstain/architecture/order/score_orders.py","abstain/architecture/order/results.json"),
    ("abstain/architecture/order/ancestry/project.py","abstain/architecture/order/ancestry/prediction_manifest.json"),
    ("abstain/architecture/order/ancestry/refine.py","abstain/architecture/order/ancestry/refined.json"),
    ("abstain/architecture/order/ancestry/grade.py","abstain/architecture/order/ancestry/results.json"),
)
PRESENTATION=(("exhibit/verify.py","exhibit/verification.json"),("paper/verify.py","paper/verification.json"),
              ("video/record.py","video/verification.json"))
REQUIRED=(
    "verify_release.py","REPORT_RU.md","RELATED_RU.md","conflicts/REPORT_RU.md","conflicts/example.json",
    "conflicts/diagnoses.json.gz","incremental/REPORT_RU.md","incremental/deferred/REPORT_RU.md",
    "incremental/observed/REPORT_RU.md","incremental/observed/projection.json.gz","incremental/observed/answers.json.gz",
    "abstain/REPORT_RU.md","abstain/architecture/REPORT_RU.md","abstain/architecture/order/REPORT_RU.md",
    "abstain/architecture/order/calendar.json","abstain/architecture/order/order-log.jsonl.gz",
    "abstain/architecture/order/ancestry/PROTOCOL_RU.md","abstain/architecture/order/ancestry/REPORT_RU.md",
    "abstain/architecture/order/ancestry/predictions.jsonl.gz",
    "abstain/architecture/order/ancestry/ancestry.json","abstain/architecture/order/ancestry/commit-receipt.json",
    "abstain/architecture/order/ancestry/results-refined.json",
    "exhibit/README.md","exhibit/serve.py","exhibit/stream.html","exhibit/index.html","exhibit/prefix_view.py",
    "paper/paper.pdf","paper/paper.tex","paper/conflict.png","paper/stream.pdf",
    "video/walkthrough.mp4","video/captions.srt",
    *(s for pair in (*LOCAL,*PRESENTATION) for s in pair),
)


def load(path):
    path=Path(path)
    if not path.is_absolute():path=HERE/path
    raw=path.read_bytes()
    if path.suffix==".gz":raw=gzip.decompress(raw)
    if path.name.endswith(".jsonl.gz"):return [json.loads(v) for v in raw.splitlines()]
    return json.loads(raw)


def upstream():
    # Release hashes pin already published local source manifests; no Git history or network is needed.
    roots={
        75:("65d8fcc126f783063176e69a03551ff58626cbdddf68d9e427190a366f0fa3b0",
            ["cold/roster.json.gz","transfer/roster.json.gz"]),
        76:("f451935f82599a2ae30ce52ff5272046f88c4631e1f175941dcf191ad4b913d8",
            ["official/inputs.jsonl.gz","official/file_labels.jsonl.gz","official/label_manifest.json",
             "official/prediction_manifest.json","astar/engine.py"]),
        77:("8e53b14991da64c7a3c352a53f911badf594b0bc1dea5ca03429d83dde06308d",
            ["pins/answers.json.gz","pins/summary.json","pins/study.py","point/sparse/sparse_world.py",
             "deploc/inputs.jsonl.gz","deploc/labels.jsonl.gz","deploc/prediction_manifest.json",
             "deploc/label_manifest.json","deploc/source_manifest.json","imports/seal.json","imports/multiread/seal.json"]),
    }
    for num,(sig,names) in roots.items():
        root=EXP/f"graph_memory_round{num}"
        p=root/"artifact-digests.json"
        need(digest(p)==sig,f"Upstream R{num} manifest differs")
        records=load(p)
        for name in names:
            f=root/name
            key=name if num==75 else f.relative_to(REPO).as_posix()
            need(digest(f)==records[key],f"Archived source changed: {key}")


def conflicts():
    prior=load(R77/"pins/answers.json.gz")
    old={(w["family"],tuple(w["window"]),file):(base,answers) for w in prior for file,base,answers in w["rows"]}
    observed=load("conflicts/diagnoses.json.gz")
    counters=defaultdict(Counter)
    keys=set()
    for r in observed:
        token=r["family"],tuple(r["window"]),r["file"]
        need(token not in keys,"Duplicate conflict query")
        keys.add(token)
        base,answers=old[token]
        axes=sorted(submasks(base))
        need(base==r["base"] and len(axes)==len(answers),"Conflict axes changed")
        unrestricted=r["budgets"]["unlimited"]
        for pin,witness in zip(axes,answers):
            free=witness is not None
            small=all(c & pin != c for c in unrestricted["cores"] if c.bit_count()<=2)
            dual=all(c & pin != c for c in unrestricted["cores"])
            trace=any((t&pin)==0 for t in unrestricted["traces"])
            need(dual==trace==free,"Unlimited conflict diagnosis disagrees with archived exact answers")
            counters[token[0]].update(all_pins=1,possible=int(free),pair_false_allow=int(small and not free))
        counters[token[0]].update(queries=1)
    need(keys==set(old),"Missing archived conflict queries")
    published=load("conflicts/summary.json")
    for fam,counts in counters.items():
        need(all(published[fam]["unlimited"].get(k,0)==v for k,v in counts.items()),"Conflict population summary")
    ex=load("conflicts/example.json")
    demo=load("exhibit/verification.json")
    need(demo["minimal_conflicts"]==[ex["core"]] and set(demo["alternatives"])==set(onebits(ex["core"]))
         and demo["sql_worlds"]==1<<len(ex["groups"])
         and demo["budgeted_selections"]==len(ex["masks"])*len(published[ex["family"]]),"Exhibit is a different conflict")
    n=len(ex["events"])
    need(demo["stream"]["prefixes"]==n and demo["stream"]["worlds"]==(1<<n)-1,"Growing-history demo scope")


def submasks(mask):
    s=mask
    while s:
        yield s
        s=(s-1)&mask
    yield 0


def onebits(mask):
    while mask:
        bit=mask&-mask
        yield bit
        mask^=bit


def streams():
    prefix=load("incremental/prefixes.json.gz")
    main=load("incremental/summary.json")
    n=sum(len(v["prefixes"]) for v in prefix.values())
    worlds=sum(1<<(p["h"]-1) for v in prefix.values() for p in v["prefixes"])
    need((n,worlds)==(main["full_prefixes"],main["worlds"]),"Stream prefix or exact-world population changed")
    for family,stats in main["families"].items():
        panel={k:v for k,v in prefix.items() if v["family"]==family}
        need(stats["tasks"]==len({v["task_hash"] for v in panel.values()})==len(panel),"Duplicate stream task")
        counts=Counter()
        for v in panel.values():
            rows=v["prefixes"]
            need([p["h"] for p in rows]==list(range(2,len(rows)+2)),"Noncontiguous prefixes")
            for p in rows:
                a=p["answer"]
                counts["unreachable" if a is None else "changed" if a[0] else "initial"]+=1
                if a is not None:
                    need(a[1]==a[2].bit_count() and 0<=a[2]<(1<<(p["h"]-1)),"Withdrawal mask exceeds current prefix")
        need(counts==stats["each"]["status"],"Canonical stream status counts")
    for f in ("incremental/timings.json.gz","incremental/ablation/timings.json.gz","incremental/deferred/timings.json.gz"):
        raw=load(f)
        need({r[1] for r in raw["raw"]}==set(prefix),"Timed query did not match the same archived task")
    deferred=load("incremental/deferred/summary.json")
    for fam,part in deferred["families"].items():
        rows={k:v["prefixes"] for k,v in prefix.items() if v["family"]==fam}
        totals=Counter()
        for uid,stream in rows.items():
            reads=[r["h"] for r in stream if sha256(f"R78-defer|{uid}|{r['h']}".encode()).digest()[0]<96]
            final=len(stream)+1
            totals.update(reads=len(reads),events=final,B_indexed_events=sum(reads),
                          D_indexed_events=max(reads,default=0),tail_events=final-max(reads,default=0))
        need(all(part["irregular"]["work"][k]==v for k,v in totals.items()),"Irregular demand differs from registered requests")
        need(part["none"]["work"]["D_indexed_events"]==0 and part["each"]["work"]["tail_events"]==0,
             "Unexpected eager work at zero reads or final pending tail on dense reads")


def score_links():
    archived=load(R77/"deploc/inputs.jsonl.gz")
    loc={("locagent",r["id"],r["run"]):r["ranking"] for r in archived}
    source=load("abstain/architecture/rankings.jsonl.gz")
    ranking=dict(loc)
    for r in source:
        k=(r["method"],r["id"],r["run"])
        need(k not in ranking,"Duplicate ranker prediction")
        ranking[k]=r["files"]
    info=load("abstain/architecture/sources.json")
    need(info["rows"]==len(source)==sum(v["projected"] for v in info["artifacts"]),"Ranker projection census")
    old_gold={r["id"]:set(r["gold"]) for r in load(R77/"deploc/labels.jsonl.gz") if r["gold"]}
    pred=load("abstain/architecture/predictions.jsonl.gz")
    feature={(r["method"],r["id"],r["run"],r["order"]):r for r in pred}
    need(len(feature)==len(pred)==2*len(ranking),"Ordered architecture graph census")
    observed=load("abstain/architecture/paired.jsonl.gz")
    expected={k for k in feature if k[1] in old_gold}
    keys=set()
    quotas=defaultdict(lambda:[0,0.0])
    for r in observed:
        k=r["method"],r["id"],r["run"],r["order"]
        need(k not in keys,"Repeated scored architecture observation")
        keys.add(k)
        f=feature[k]
        paths=ranking[k[:3]]
        gold=old_gold[r["id"]]
        base=set(paths[:3])
        need((r["n"],r["g"],r["base"],r["base_tp"],r["hit"])==
             (len(paths),len(gold),len(base),len(base & gold),int(len(paths)>=4 and paths[3] in gold)),
             "Fourth-file grading disagrees with unmodified ranking and original label")
        need(r["p"]["EDGE"]==float(f["edge"] and len(paths)>=4) and r["p"]["TOP4"]==float(len(paths)>=4)
             and r["p"]["TOP3"]==0 and 0<=r["p"]["MATCH"]<=1,"Fourth slot choice inconsistent")
        if len(paths)>=4:
            q=quotas[r["method"],r["order"],r["repo"],r["run"],f["pop"],f["local"]]
            q[0]+=r["p"]["EDGE"];q[1]+=r["p"]["MATCH"]
    need(keys==expected and all(isclose(a,b,abs_tol=1e-10) for a,b in quotas.values()),
         "Missing scored task/order or unequal expected reads in a matched stratum")
    primary=load("abstain/paired.jsonl.gz")
    lookup={(r["id"],r["run"],r["split"]):r for r in primary}
    for r in observed:
        if r["method"]=="locagent":
            prior=lookup[r["id"],r["run"],"TRANSFER" if r["order"]=="forward" else "TRANSFER_REVERSE"]
            need(all(r[name]==prior[name] for name in ("repo","n","g","base","base_tp","hit")) and
                 all(r["p"][s]==prior["inclusion"][s] for s in ("TOP3","TOP4","EDGE")),
                 "LocAgent architecture comparison changed original scored choices")


def observed_links():
    folder=HERE/"incremental/observed"
    if not (folder/"summary.json").is_file():return
    inputs=load(folder/"projection.json.gz")
    receipts=load(folder/"answers.json.gz")
    expected={(r["family"],r["uid"]):r for r in receipts}
    need(len(inputs)==len(expected)==len(receipts),"Observed read-stream census")
    summaries=load(folder/"summary.json")["families"]
    totals=defaultdict(Counter)
    for r in inputs:
        case=expected[r["family"],r["uid"]]
        need(case["nodes"]==r["nodes"] and case["section"]==r["section"],"Observed branches differ")
        seen=set();cache={};actual=[];h=0
        for op,value in r["ops"]:
            if op=="w":
                seen.update(value);cache.clear();h+=1
                continue
            need(op=="r","Unknown trace operation")
            answer=case["observations"][len(actual)]
            need(answer[:2]==[h,value] and ((value in seen)==(answer[2]=="visible")),
                 "Read target was graded with new or unrelated observations")
            if value not in seen:
                need(answer[3] is None,"Unseen file received a withdrawal")
                totals[r["family"]]["missing"]+=1
            elif value in cache:
                need(answer[3]==cache[value],"Different response on the same prefix and file")
                totals[r["family"]]["cached_visible_reads"]+=1
            else:
                totals[r["family"]]["solver_reads"]+=1;cache[value]=answer[3]
            actual.append(answer)
        need(actual==case["observations"] and h<=10,"Dropped read or incorrect horizon")
        totals[r["family"]].update(tasks=1,reads=len(actual),searches=h)
    need(set(totals)==set(summaries) and all(totals[f][key]==summaries[f]["work"].get(key,0)
         for f in totals for key in totals[f]),"Observed load summary")
    need({(r[1],r[2]) for r in load(folder/"timings.json.gz")["raw"]}==set(expected),"Missing timed observed tasks")


def chronological_links():
    directory=HERE/"abstain/architecture/order"
    path=directory/"predictions.jsonl.gz"
    if not path.is_file():return
    calendar=load(directory/"calendar.json")
    sources=load(R77/"deploc/source_manifest.json")
    need(calendar["metadata_sha256"]==sources["metadata_sha256"] and
         calendar["benchmark_sha256"]==load(R77/"deploc/label_manifest.json")["release_file_sha256"],
         "Historical dates reference a different benchmark release")
    time_by={r["id"]:r for r in calendar["rows"]}
    observed=load(path)
    manifest=load(directory/"prediction_manifest.json")
    need(len(observed)==manifest["rows"]==348 and len(time_by)==29,"Chronological handoff population")
    field=manifest["time_field"]
    need(field==("timestamp" if all(r["timestamp"] for r in time_by.values()) else "day"),"Chronology field fallback")
    files={(r["method"],r["id"],r["run"]):r["files"] for r in load("abstain/architecture/rankings.jsonl.gz")}
    files.update({("locagent",r["id"],r["run"]):r["ranking"] for r in load(R77/"deploc/inputs.jsonl.gz")})
    data=defaultdict(list)
    for r in observed:
        data[r["repo"],r["method"],r["run"]].append(r)
    need(len(data)==24 and len(files)==len(observed),"Wrong number of source streams")
    for (_,method,run),part in data.items():
        for label,clock in (("time",field),("day","day")):
            by_time=defaultdict(list)
            for row in part:
                by_time[time_by[row["id"]][clock]].append(row)
            seen=set()
            edges=set()
            for stamp,group in sorted(by_time.items()):
                for row in group:
                    paths=files[method,row["id"],run][:4]
                    has=len(paths)==4
                    pop=has and paths[3] in seen
                    edge=has and any(frozenset((p,paths[3])) in edges for p in paths[:3])
                    need(row[label]=={"edge":edge,"pop":pop},"Timing leaked across a date boundary")
                # Deliberately write the whole timestamp block after all reads in that block.
                for row in group:
                    prefix=files[method,row["id"],run][:4]
                    seen.update(prefix)
                    edges.update(frozenset((v,w)) for i,v in enumerate(prefix) for w in prefix[i+1:])
    if (directory/"order-log.jsonl.gz").is_file():
        orders=load(directory/"order-log.jsonl.gz")
        result=load(directory/"results.json")
        need(len(orders)==result["random_orders"]==4096 and
             result["systems"]==["agentless","cosil","rrl","locagent"],"Permutation sensitivity populations")
        counts=Counter()
        for row in orders:
            need(len(row)==4 and all(len(obs)==4 for obs in row),"Bad permutation log width")
            delta=sum(r[2]-r[3] for r in row[:3])/3
            counts["equal" if abs(delta)<1e-12 else "positive" if delta>0 else "negative"]+=1
        need(all(result["pooled_orders"]["delta"][k]==counts[k] for k in ("equal","positive","negative")),
             "Pooled permutation signs disagree with raw ranker metrics")
        labels={r["id"]:set(r["gold"]) for r in load(R77/"deploc/labels.jsonl.gz") if r["gold"]}
        expected=defaultdict(lambda:[0.,0.])
        for r in observed:
            if r["id"] not in labels:continue
            k=r["method"],r["id"],r["run"]
            donor_count=r["edge_mask"].bit_count()
            prob=donor_count/(1+donor_count)
            expected[r["method"]][0]+=prob
            paths=files[k]
            if len(paths)>=4 and paths[3] in labels[r["id"]]:
                expected[r["method"]][1]+=prob
        for method,(reads,hits) in expected.items():
            published=result["orders"][method]["exact"]
            need(isclose(reads,published["extra"]) and isclose(hits,published["hit"]),
                 "Permutation expected utility inconsistent with donors and held-out labels")


def ancestry_scoring(directory, lookup, filename):
    output=directory/filename
    if not output.is_file():return
    score=load(output)
    gold=[r for r in load("abstain/architecture/paired.jsonl.gz") if r["order"]=="forward"]
    previous={(r["method"],r["id"],r["run"]):r["local"] for r in load(directory.parent/"predictions.jsonl.gz")}
    for method,report in score["systems"].items():
        rows=[r for r in gold if r["method"]==method]
        bound=[lookup[method,r["id"],r["run"]] for r in rows]
        undecided=sum(any(lo!=hi for lo,hi in q.values()) for q in bound)
        need(len(rows)==report["episodes"] and len({r["id"] for r in rows})==report["tasks"] and
             undecided==report["uncertain_episodes"],"Ancestry grading population or uncertainty")
        if undecided:
            outer=report["outer_bounds"]
            for key,actual in (("fourths",[1]*len(rows)),("hits",[r["hit"] for r in rows])):
                endpoints=[sum(w*int(q["edge"][i]) for w,q in zip(actual,bound)) for i in (0,1)]
                need(outer[key]==endpoints,"Incomplete ancestry mistaken for a point estimate")
            continue
        strata=defaultdict(list)
        for i,(r,q) in enumerate(zip(rows,bound)):
            if r["n"]>=4:
                key=r["repo"],r["run"],q["pop"][0],previous[method,r["id"],r["run"]]
                strata[key].append(i)
        chance=[0.]*len(rows)
        edge=[q["edge"][0] for q in bound]
        for group in strata.values():
            pr=sum(edge[i] for i in group)/len(group)
            for i in group:chance[i]=pr
        for arm,probs in (("EDGE",edge),("MATCH",chance)):
            result=report["methods"][arm]
            reads=sum(probs)
            hits=sum(p*r["hit"] for p,r in zip(probs,rows))
            f1=[]
            for run in (1,2,3):
                subset=[(r,p) for r,p in zip(rows,probs) if r["run"]==run]
                tp=sum(r["base_tp"]+r["hit"]*p for r,p in subset)
                denom=sum(r["base"]+r["g"]+p for r,p in subset)
                f1.append(2*tp/denom if denom else 0.)
            need(isclose(result["mean_F1"],sum(f1)/3,abs_tol=1e-12) and
                 isclose(result["fourths"],reads,abs_tol=1e-12) and isclose(result["fourth_hits"],hits,abs_tol=1e-12),
                 "Ancestry fourth-file decision and cost-matched author metric disagree")


def refined_ancestry(directory,pairs,nodes,files,bounds):
    refined=directory/"refined.json"
    if not refined.is_file():return
    patch=load(refined)
    receipt=load(directory/"commit-receipt.json")
    links=defaultdict(set)
    for info in nodes.values():
        links[info["repo"]].add((info["base"],info["fix"]))
    for (repo,a,b),value in pairs.items():
        if value=="yes":links[repo].add((nodes[a]["fix"],nodes[b]["base"]))
    chain=receipt["positive_path_child_to_parent"]
    repo=receipt["repo"]
    need(chain[0]==receipt["target_base"] and chain[-1]==receipt["donor_fix"] and len(set(chain))==len(chain)
         and len(receipt["objects"])==len(chain)-1,"Commit receipt endpoints or length")
    for child,parent,record in zip(chain,chain[1:],receipt["objects"]):
        need(record["child"]==child and parent in record["parents"] and record["object_bytes"]>0
             and len(bytes.fromhex(record["object_sha256"]))==32,"Unsubstantiated metadata chain step")
        links[repo].add((parent,child))
    # A closure witness may abbreviate the verified direct Git chain as a single edge.
    links[repo].add((chain[-1],chain[0]))
    updated=dict(pairs)
    replacements=set()
    for rec in patch["refined_pairs"]:
        a,b=rec["donor"],rec["target"]
        key=nodes[a]["repo"],a,b
        p=rec["closure_endpoint_chain"]
        need(pairs[key]=="unknown" and key not in replacements and p[0]==nodes[a]["fix"] and
             p[-1]==nodes[b]["base"] and all(step in links[key[0]] for step in zip(p,p[1:])),
             "A refined ancestry pair lacks a chain in the same repository")
        replacements.add(key)
        updated[key]="yes"
    need(replacements=={k for k,v in pairs.items() if v=="unknown"} and
         Counter(updated.values())==patch["pair_counts"],"Refinement changed known evidence or omitted an open pair")
    new={}
    for repo,method,run,target,edge,pop in patch["bounds"]:
        k=method,target,run
        need(k in files and k not in new and repo==nodes[target]["repo"],"Invalid refined ranking key")
        paths=files[k]
        supports=[set(files[method,donor,run][:4]) for (proj,donor,dst),value in updated.items()
                  if proj==repo and dst==target and value=="yes"]
        actual_pop=len(paths)>=4 and any(paths[3] in s for s in supports)
        actual_edge=len(paths)>=4 and any(paths[3] in s and s.intersection(paths[:3]) for s in supports)
        need((actual_edge,actual_pop)==(edge,pop) and
             all(bounds[k][name][0]<=v<=bounds[k][name][1] for name,v in (("edge",edge),("pop",pop))),
             "Refined read decision escaped original uncertainty bounds or source rankings")
        new[k]={"edge":[edge,edge],"pop":[pop,pop]}
    need(set(new)==set(bounds),"Missing refined read decisions")
    ancestry_scoring(directory,new,"results-refined.json")


def ancestry_links():
    directory=HERE/"abstain/architecture/order/ancestry"
    picks=directory/"predictions.jsonl.gz"
    if not picks.is_file():return
    calendar_path=directory.parent/"calendar.json"
    clock=load(calendar_path)["rows"]
    # The first pre-outcome census intentionally kept unresolved pairs. Later evidence is a separate layer.
    first_commit={"ancestry.json":"08262a1b1c0af677fd4000b8ad4d40e32d3486416f6e1896e4a01522134f09ba",
                  "predictions.jsonl.gz":"ba56d24e1f87e92f4bab26274593e92430468e8f8e90aa4d753b8eb9a4bc5303",
                  "prediction_manifest.json":"65ef16c3f67a3e544fb109592c3c59170b550221b468d8e7b0af85d921bbae03"}
    need(all(digest(directory/f)==h for f,h in first_commit.items()),"Original ancestry decisions differ from c8cb78ef")
    evidence=load(directory/"ancestry.json")
    need(evidence["calendar_sha256"]==digest(calendar_path),"Git proofs and timestamps use different calendars")
    nodes={r["id"]:r for r in clock}
    expected_pairs={(a["repo"],a["id"],b["id"]) for a in clock for b in clock
                    if a["repo"]==b["repo"] and a["timestamp"]<b["timestamp"]}
    pairs={}
    for p in evidence["proofs"]:
        repo,a,b=p["repo"],p["donor"],p["target"]
        key=(repo,a,b)
        need(key not in pairs and key in expected_pairs and p["value"] in ("yes","no","unknown")
             and p.get("proof"),"Duplicate, misordered or unclassified Git ancestry observation")
        if "path" in p:
            witness=p["path"]
            need(p["value"]=="yes" and witness[0]==nodes[a]["fix"] and witness[-1]==nodes[b]["base"]
                 and len(set(witness))==len(witness),"Commit witness endpoints do not match benchmark revisions")
        pairs[key]=p["value"]
    need(set(pairs)==expected_pairs,"Missing strictly-earlier within-repository ancestry pairs")
    manifest=load(directory/"prediction_manifest.json")
    need(Counter(pairs.values())==manifest["pair_counts"] and
         sha256(gzip.decompress(picks.read_bytes())).hexdigest()==manifest["prediction_jsonl_sha256"],
         "Ancestry census or sealed prediction digest")
    files={(r["method"],r["id"],r["run"]):r["files"] for r in load("abstain/architecture/rankings.jsonl.gz")}
    files.update({("locagent",r["id"],r["run"]):r["ranking"] for r in load(R77/"deploc/inputs.jsonl.gz")})
    timestamps={(r["method"],r["id"],r["run"]):r["time"] for r in load(directory.parent/"predictions.jsonl.gz")}
    choices=load(picks)
    need(len(choices)==manifest["rows"]==len(files)==len(timestamps) and
         {(r["method"],r["id"],r["run"]) for r in choices}==set(files),"Inconsistent ancestry ranker/task/run census")
    bounds={}
    fixed=0
    for r in choices:
        method,target,run=r["method"],r["id"],r["run"]
        k=method,target,run
        paths=files[k]
        supports={"pop":set(),"edge":set()}
        if len(paths)>=4:
            for (repo,donor,t),status in pairs.items():
                if target!=t:continue
                history=set(files[method,donor,run][:4])
                if paths[3] in history:
                    supports["pop"].add(status)
                    if history.intersection(paths[:3]):
                        supports["edge"].add(status)
        total={}
        for name,available in supports.items():
            low="yes" in available
            high=low or "unknown" in available
            need(bool(available)==timestamps[k][name] and r["bounds"][name]==[low,high],
                 "Ancestry and calendar disagree on file or edge, or unknown donor was silently discarded")
            total[name]=low==high
        bounds[k]=r["bounds"]
        fixed+=int(all(total.values()))
    need(fixed==manifest["fully_determined_decisions"],"Ancestry certainty population changed")
    ancestry_scoring(directory,bounds,"results.json")
    refined_ancestry(directory,pairs,nodes,files,bounds)


def media_links():
    paper=HERE/"paper/verification.json"
    if paper.is_file():
        rec=load(paper)
        need(len(rec["pages"])==4 and all(v["words"]>0 for v in rec["pages"]),"Paper page count or contents")
        for rel,expected in rec["files"].items():
            f=(HERE/rel).resolve()
            need(f.is_relative_to(HERE) and digest(f)==expected,f"Paper source association changed: {rel}")
        table=load("incremental/ablation/summary.json")["families"]
        for fam,modes in rec["panel_p95_us"].items():
            for m,plans in modes.items():
                need(all(table[fam][m]["timing_us"][s]["p95"]==v for s,v in plans.items()),"Paper latency and raw study")
    video=HERE/"video/verification.json"
    if video.is_file():
        rec=load(video)
        clip=HERE/"video/walkthrough.mp4"
        need(digest(clip)==rec["sha256"] and clip.stat().st_size==int(rec["ffprobe"]["format"]["size"])
             and digest(HERE/"video/captions.srt")==rec["captions_sha256"] and rec["full_decode"],"Video or captions changed")
        spans=load("video/timeline.json")
        need(spans and all(0<=s["start"]<s["end"] for s in spans) and
             all(a["end"]<=b["start"]+.001 for a,b in zip(spans,spans[1:])),"Recorded scene order or duration")


def commands(preflight,presentation):
    completed=0
    for script,receipt in (*LOCAL,*PRESENTATION):
        if not (HERE/script).is_file() or not (HERE/receipt).is_file():
            if preflight:continue
            raise ValueError(f"Missing script or outcome: {script}, {receipt}")
        if (script,receipt) in PRESENTATION and not presentation:
            if script!="exhibit/verify.py":continue
        extra=["--browser"] if presentation and script=="exhibit/verify.py" else []
        env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"}
        f=HERE/script
        proc=subprocess.run([sys.executable,"-B","-X","utf8",f.name,"--verify",*extra],cwd=f.parent,env=env,
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        need(proc.returncode==0,f"{script}\n"+proc.stdout.decode("utf-8","replace")[-2000:])
        completed+=1
        print("PASS",script,*extra,flush=True)
    return completed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--verify",action="store_true",help="Verify manifest then replay data and SQL")
    mode.add_argument("--write-manifest",action="store_true",help="Seal the completed release inventory")
    mode.add_argument("--preflight",action="store_true",help="Verify available artifacts during release assembly")
    parser.add_argument("--presentation",action="store_true",help="Also exercise Chromium, rendered PDF and video")
    args=parser.parse_args()
    need(not sys.flags.optimize,"Assertions required for frozen and current scientific verifiers")
    before=inventory()
    if not args.preflight:
        for name in REQUIRED:
            need((HERE/name).is_file(),f"Release incomplete: {name}")
        need(PROGRESS.is_file(),"Shareable progress report missing")
        for p in before:
            if p.endswith(".md"):utils.utils.verify_links(REPO/p)
        if not args.write_manifest:
            need(MANIFEST.is_file(),"No final SHA-256 manifest")
            old=load(MANIFEST)
            diff=sorted(k for k in old.keys()|before.keys() if old.get(k)!=before.get(k))
            need(not diff,"Release changed: "+", ".join(diff))
    upstream()
    conflicts()
    streams()
    score_links()
    chronological_links()
    ancestry_links()
    observed_links()
    media_links()
    if args.write_manifest:
        need(before==inventory(),"An artifact changed during sealing")
        data=(json.dumps(before,sort_keys=True,indent=2)+"\n").encode()
        tmp=MANIFEST.with_suffix(".json.partial")
        tmp.write_bytes(data)
        tmp.replace(MANIFEST)
        print(f"Recorded {len(before)} files. Run --verify --presentation for full replays.")
        return
    n=commands(args.preflight,args.presentation)
    if args.preflight:
        print(f"Preflight passed {n} local replay commands; checksums not sealed.")
    else:
        need(before==inventory()==load(MANIFEST),"Artifact changed during verification")
        print(f"Verified {len(before)} files, upstream release hashes, cross-study data and {n} offline replays.")


if __name__=="__main__":
    main()
