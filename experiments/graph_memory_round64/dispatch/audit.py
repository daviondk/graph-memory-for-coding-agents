"""Independent ranking, release, metric, algebraic and SQLite count audit for the dispatch study."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
from itertools import combinations,permutations
import json
from pathlib import Path
import sqlite3

# Reuse only the already-fixed R63 feature and fusion proposals and the selector under finite test.
from predict import BASE,HERE,R63,SOURCES,digest,path_rank,read,restrict,write


def promote(original,fused,support):
    stationary=set()
    buckets=defaultdict(list)
    wanted=[v for v in fused if v in original]
    for j,candidate in enumerate(original):
        dest=wanted.index(candidate)
        if candidate in support and dest<j:
            buckets[dest].append(candidate)
        else:
            stationary.add(candidate)
    stream=[]
    for j,c in enumerate(original):
        stream.extend(buckets[j])
        if c in stationary:
            stream.append(c)
    assert [c for c in stream if c in stationary]==[c for c in original if c in stationary]
    mobile=set(original)
    iterator=iter(stream)
    result=[next(iterator) if slot in mobile else slot for slot in range(len(fused))]
    assert sorted(result)==list(range(len(result)))
    return result


def finite():
    configs=0
    later=0
    for n in range(1,6):
        all_=list(range(n))
        for frozen_bits in range(2**n):
            mobile=[i for i in all_ if not (frozen_bits>>i)&1]
            for ordered in permutations(mobile):
                it=iter(ordered)
                fused=[next(it) if i in mobile else i for i in all_]
                for flags in range(2**len(mobile)):
                    support={p for j,p in enumerate(mobile) if flags>>j & 1}
                    expected=promote(mobile,fused,support)
                    assert expected==restrict(mobile,fused,support)
                    assert all(expected[i]==i for i in all_ if i not in mobile)
                    stationary=[i for i in mobile if i not in support or ordered.index(i)>=mobile.index(i)]
                    assert sorted(stationary,key=expected.index)==stationary
                    if not support:
                        assert expected==all_
                    if any(expected.index(i)>i for i in support):
                        later+=1
                    configs+=1
    return dict(max_n=5,configurations=configs,examples_some_supported_file_ends_later=later)


def history():
    exp=R63.parent
    data={}
    for path in (exp/"graph_memory_round55/benchmark_history/history.json.gz",
                 exp/"graph_memory_round56/code2test/histories.json.gz",R63/"dense_transfer/extra-history.json.gz"):
        for sha,entry in read(path).items():
            if sha in data:
                assert data[sha]==entry
            data[sha]=entry
    return data


def source_windows(past):
    # Source is newest first. Collect at most eight complete sets for each file.
    events=defaultdict(list)
    for rev,m,names in past:
        if 2<=m<=20:
            assert len(set(names))==len(names)==m
            for name in names:
                if len(events[name])<8:
                    events[name].append((rev,m,names))
    return events


def verify_inputs(rows,canonical,raw):
    extra=read(R63/"dense_transfer/extra-history.json.gz")
    exempt=read(R63.parent/"graph_memory_round54/code_links/source.json")["excluded"]
    n=0
    for q,r in rows.items():
        anchors=[] if q in exempt else canonical[q]["anchors"]
        assert r["anchors"]==anchors
        if not anchors:
            expected="edit_disabled_"+exempt[q] if q in exempt else "no_structured_anchor"
            assert r["events"]==[] and r["status"]==expected and "prefix_length" not in r
            continue
        entry=raw[r["base"]]
        history=entry["history"]
        assert entry["repo"]==r["repo"] and history[0][0]==r["base"] and r["prefix_length"]==len(history)<=64
        assert r["status"]==("acquired" if r["base"] in extra else "archived")
        by_anchor=source_windows(history)
        expected=[]
        for a in anchors:
            events=[]
            for sha,size,files in by_anchor.get(a,()):
                positives=[j for j,p in enumerate(r["paths"]) if p in files and p not in anchors]
                events.append([sha,size,positives])
                n+=1
            expected.append(events)
        assert r["events"]==expected
    return n


def base_checks(tag,cache,inputs,truth):
    name,pin,key=SOURCES[tag]
    assert digest(cache/name)==pin
    canonical=read(R63/"codenib/source_audit/canonical.json.gz")
    report=read(cache/"arb_full.json")
    assert digest(cache/"arb_full.json")=="fcea25b52aa465da724c70d0f9e3880fe40e02408c57d393ae60f04e1ffa67d9"
    original={r["sample_id"]:r for r in read(cache/name)}
    assert set(report["case_order"])==set(inputs)==set(original)==set(canonical)
    max_error=0.
    for j,q in enumerate(report["case_order"]):
        source=original[q]
        native=source["ranked_files"]
        gold=set(canonical[q]["gold_files"])
        assert len(native)==len(set(native))==report["cases"][key]["ranking_depth"][j]
        assert inputs[q]["paths"]==native[:20] and (inputs[q]["repo"],inputs[q]["base"],inputs[q]["kind"])==(
            canonical[q]["repo"],canonical[q]["base"],canonical[q]["kind"])
        ranks=sorted(i+1 for i,p in enumerate(native) if p in gold)
        assert truth[q]["original_ranks"]==ranks and truth[q]["gold_size"]==len(gold)
        recorded=dict(zip(report["metric_order"],report["cases"][key]["metrics"][j],strict=True))
        assert {k:recorded[k] for k in truth[q]["official"]}==truth[q]["official"]
        expected={f"Recall@{k}":sum(n<=k for n in ranks)/len(gold) for k in (5,10,20)}
        expected["MRR"]=1/min(ranks) if ranks else 0
        max_error=max(max_error,max(abs(recorded[k]-v) for k,v in expected.items()))
    assert max_error<=1e-6
    return dict(source_lists=len(original),native_receipt_cells=len(original)*4,max_release_rounding_error=max_error)


def ranked(q,row):
    proposed,_=path_rank.build_row(q,row)
    candidates=[i for i,p in enumerate(row["paths"]) if p not in row["anchors"]]
    votes=Counter(i for group in row["events"] for rev,size,idx in group for i in idx)
    supported={i for i in votes if votes[i]}
    placebo=set()
    strata=defaultdict(list)
    for i in candidates:
        p=row["paths"][i]
        similarity=max((path_rank.similarity(a,p) for a in row["anchors"]),default=(0,)*5)
        tie=sha256(q.encode()+b"\x00"+p.encode()).digest()
        strata[similarity].append((tie,i))
    for group in strata.values():
        members=[i for _,i in sorted(group)]
        for idx,i in enumerate(members):
            if i in supported:
                placebo.add(members[idx-1])
    direct=proposed["path_history"]
    results={"native":proposed["native"],"history":proposed["history"],"unrestricted":direct,
             "gate":direct if supported else proposed["native"]}
    for m,p,s in (("restricted",direct,supported),("history_direction",proposed["history"],supported),
                  ("path_direction",proposed["path"],supported),("placebo",proposed["path_reassigned"],placebo)):
        results[m]=promote(candidates,p,s)
    return dict(orders=results,supported=sorted(supported),surrogate=sorted(placebo)),votes


def query_scores(order,truth):
    ranking=list(order)
    gold={r-1 for r in truth["original_ranks"]}
    new=[k+1 for k,p in enumerate(ranking) if p in gold]
    new.extend(k+1 for k in gold if k>=20)
    first=min(new,default=0)
    return dict({f"Recall@{k}":sum(i<=k for i in new)/truth["gold_size"] for k in (1,5,10,20)},
                MRR=1/first if first else 0,**{"Hit@5":int(0<first<=5)})


def independent_sql(checks,history_rows,raw,check_stats):
    # Single independent SQL relation with original path strings, rather than server IDs/precomputed counts.
    total=Counter()
    for base,cases in checks.items():
        by_anchor=source_windows(history_rows[base]["history"]) if base in history_rows else {}
        rows=[(a,p,n) for a,events in by_anchor.items()
              for p,n in Counter(p for _,_,paths in events for p in paths if p!=a).items()]
        with sqlite3.connect(":memory:") as db:
            db.executescript("CREATE TABLE co(a TEXT,p TEXT,n INTEGER,PRIMARY KEY(a,p));"
                             "CREATE TEMP TABLE given(a TEXT PRIMARY KEY);CREATE TEMP TABLE allowed(p TEXT PRIMARY KEY);")
            db.executemany("INSERT INTO co VALUES(?,?,?)",rows)
            for x in raw:
                build=x["construction"][base]
                assert (build["files"],build["degree_rows"],build["edges"])==(len(by_anchor),len(by_anchor),len(rows))
            for tag,q,row,expected in cases:
                db.execute("DELETE FROM given")
                db.execute("DELETE FROM allowed")
                anchors=set(row["anchors"]); pool=set(row["paths"])-anchors
                active=anchors.intersection(by_anchor)
                known=pool.intersection(by_anchor)
                db.executemany("INSERT INTO given VALUES(?)",[(a,) for a in active])
                db.executemany("INSERT INTO allowed VALUES(?)",[(p,) for p in known])
                matched=dict(db.execute("SELECT p,SUM(n) FROM co JOIN given USING(a) JOIN allowed USING(p) GROUP BY p"))
                assert matched=={row["paths"][k]:v for k,v in expected.items()}
                union_count=db.execute("SELECT COUNT(DISTINCT p) FROM co JOIN given USING(a)").fetchone()[0] if known else 0
                total[tag+"_votes"]+=sum(matched.values())
                total[tag+"_positive_candidate_ids"]+=len(matched)
                total[tag+"_empty"]+=not bool(matched)
                for pass_id,traces in zip(("warm","cold"),raw):
                    obs=traces["runs"][tag][q]
                    assert (obs["anchors"],obs["candidates"],obs["correct_positive_counts"])==(len(active),len(known),len(matched))
                    assert obs["setup"]["statements"]==len(anchors)+len(pool)+4
                    assert obs["setup"]["rows"]==len(active)+len(known)
                    for arm,receipt in obs["arms"].items():
                        assert receipt["evidence_rows"]==(union_count if arm=="full" else len(matched))
                        assert receipt.get("steps",0)==sum(v for k,v in receipt.items() if k.startswith("steps_"))
                        assert receipt.get("statements",0)==sum(v for k,v in receipt.items() if k.startswith("called_"))
                        acc=check_stats[(pass_id,tag,arm)]
                        acc.update(receipt)
                        acc["setup_steps"]+=obs["setup"]["steps"]
                        acc["with_setup"]+=obs["setup"]["steps"]+receipt.get("steps",0)
        total["snapshots"]+=1
    return dict(total)


def audit(cache):
    raw=[read(HERE/(p+"-operations.json.gz")) for p in ("sql","sql-cold")]
    stats=[read(HERE/(p+"-results.json")) for p in ("sql","sql-cold")]
    previous=history()
    cases=defaultdict(list)
    tags={}
    for tag in SOURCES:
        records={k:read(HERE/f"{tag}-{k}.json.gz") for k in ("inputs","truth","ranks","graded")}
        receipt=base_checks(tag,cache,records["inputs"],records["truth"])
        receipt["exact_incident_event_rows"]=verify_inputs(records["inputs"],read(R63/"codenib/source_audit/canonical.json.gz"),previous)
        permutations=metric_cells=0
        for q,row in records["inputs"].items():
            predicted,votes=ranked(q,row)
            assert predicted==records["ranks"][q]
            for m,order in predicted["orders"].items():
                vals=query_scores(order,records["truth"][q])
                assert vals==records["graded"][q][m]
                permutations+=1
                metric_cells+=len(vals)
            cases[row["base"]].append((tag,q,row,votes))
        tags[tag]=dict(**receipt,exact_rankings=permutations,all_per_query_metric_cells=metric_cells)
    check_stats=defaultdict(Counter)
    count=independent_sql(cases,previous,raw,check_stats)
    for label,totals in zip(("warm","cold"),stats):
        for tag in SOURCES:
            emitted=totals["pools"][tag]
            assert emitted["counts_verified"]==count[tag+"_positive_candidate_ids"]
            assert emitted["n_with_positive"]==345-count[tag+"_empty"]
            for method,summary in emitted["arms"].items():
                assert dict(check_stats[label,tag,method])==summary
    return dict(generators=tags,finite=finite(),historical_sql=count,
                sql_plans_per_case_and_cache_state=len(next(iter(raw[0]["runs"]["base4"].values()))["arms"]),
                status="exact")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--cache",type=Path,default=BASE)
    args=cli.parse_args()
    checks=audit(args.cache)
    if args.verify:
        assert read(HERE/"audit.json")==checks
    else:
        write(HERE/"audit.json",checks)
    print(checks)
