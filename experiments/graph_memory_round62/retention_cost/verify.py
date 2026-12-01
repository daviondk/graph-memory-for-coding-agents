"""Independent byte/operation ledger checker for all measured SQLite histories."""
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
from pathlib import Path
from statistics import fmean

HERE=Path(__file__).resolve().parent


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def encoded_length(ids):
    ids=sorted(ids)
    previous=-1
    cost=0
    for item in ids:
        gap=item-previous-1
        assert gap>=0
        cost+=max(1,(gap.bit_length()+6)//7)
        previous=item
    return cost


def verify_project(events, published, logfile, result, mode):
    identity={}
    histories=defaultdict(list)
    bodies={}
    links=Counter()
    recent=[]
    total=Counter()
    recall=[]
    short=mode.endswith("last8")
    owned=mode.startswith("owned")
    for step,((sha,paths), row) in enumerate(zip(events,logfile,strict=True)):
        paths=paths if len(paths)<=64 else []
        assert row["step"]==step
        if step in published:
            spec=published[step]
            assert sha==spec["sha"]
            i=identity.get(spec["anchor"],-1)
            assert i==row["anchor"]
            items=histories[i]
            metric=row["read"]
            blob=sum(encoded_length(bodies[j]) for j in items)
            assert encoded_length(items)==metric.get("posting_bytes",0)
            assert len(items)==metric.get("event_rows",0)
            assert blob==metric.get("event_bytes",0)
            assert blob+encoded_length(items)==metric["primary_bytes"]
            assert sum(encoded_length(v) for v in recent)==metric["prior_bytes"]
            total.update(metric)
            ids=[p for p,s in row["ranks"]]
            assert ids==spec["parents"][1 if short else 0][:8]
            expected_scores=Counter(x for j in items for x in bodies[j])
            assert all(expected_scores[p]==s for p,s in row["ranks"])
            recall.append(len(set(ids)&set(spec["visible"]))/len(spec["targets"]))
        members=sorted(identity.setdefault(p,len(identity)) for p in paths)
        recent.append(members)
        recent=recent[-32:]
        written=row["write"]
        assert written["prior_written"]==encoded_length(members)
        use=short or len(members)>1
        if members and (not owned or use):
            bodies[step]=members
            if short and owned:
                links[step]=len(members)
        expired=Counter()
        old_bytes=new_bytes=0
        if use:
            for i in members:
                old_bytes+=encoded_length(histories[i])
                histories[i].append(step)
                if short and len(histories[i])>8:
                    expired[histories[i].pop(0)]+=1
                new_bytes+=encoded_length(histories[i])
        assert written.get("posting_read",0)==old_bytes
        assert written.get("posting_written",0)==new_bytes
        assert written.get("expired_links",0)==sum(expired.values())
        if owned and short:
            deleted=0
            for j,n in expired.items():
                links[j]-=n
                if links[j]==0:
                    del links[j]
                    del bodies[j]
                    deleted+=1
            assert written.get("ref_updates",0)==len(expired)
            assert written.get("deleted_rows",0)==deleted
    assert dict(total)==result["reads"]
    assert sum(map(encoded_length,bodies.values()))==result["final"]["event_blob"]
    assert sum(map(encoded_length,histories.values()))==result["final"]["posting_blob"]
    assert len(bodies)==result["final"]["event_rows"]
    return recall


def main():
    res=read(HERE/"results.json")
    logs=read(HERE/"operations.json.gz")
    all_events=read(HERE.parent/"rank_panel/events.json.gz")
    gold=read(HERE.parent/"online_ranking/fresh-rows.json.gz")["cases"]["B"]
    for path, digest in res["sources"].items():
        assert sha256((HERE.parent/path).read_bytes()).hexdigest()==digest
    metrics={}
    for repo,stream in all_events.items():
        spec={r["step"]:r for r in gold[repo]["rows"] if r["measured"]}
        for mode in res["totals"]:
            key=repo+"/"+mode
            metrics[key]=verify_project(stream,spec,logs[key],res["projects"][key],mode)
    for mode,method in (("common/full","graph"),("common/last8","anchor8")):
        values=[metrics[r+"/"+mode] for r in all_events]
        source=read(HERE.parent/"online_ranking/fresh-results.json")["B"]["all"]
        assert sum(len(v) for v in values)==382
        assert abs(fmean(map(fmean,values))-source["equal_projects"][method]["recall"])<1e-14
    assert sum(map(len,logs.values()))==4*3097
    print("Independently checked 12,388 transition receipts, 1,528 scored reads and the two published Recall@8 endpoints.")


if __name__=="__main__":
    main()
