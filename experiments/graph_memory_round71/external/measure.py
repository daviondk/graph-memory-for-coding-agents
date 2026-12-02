"""Replay dynamic ranked guarantees on the sealed address streams."""
from collections import Counter, defaultdict
from pathlib import Path
import gzip
import json
import sys

from extract import HERE, digest, save

EXP = HERE.parents[1]
R69 = EXP / "graph_memory_round69"
sys.path.insert(0, str(EXP / "graph_memory_round70" / "necessary"))
from ranges import bounds, ranking


def load(path):
    raw=Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if Path(path).suffix==".gz" else raw)


def screen(seq, left, right):
    events = [(d, ids) for _, d, ids in seq[left:right+1]]
    n = len(events)
    pin, full = 1 << (n-1), (1 << n)-1
    front = list(ranking(events,full,3))
    one = [ranking(events,full ^ (1<<j),3) for j in range(n-1)]
    safe1 = [p for p in front if all(p in row for row in one)]
    intervals = bounds(events, pin)
    safeall = [p for p in front if not intervals[p]["can_be_absent"] and intervals[p]["high"]<=3]
    assert set(safeall) <= set(safe1)
    repeated = any(sum(p in paths for _,paths in events[:-1])>=2 for p in front)
    assert safe1==safeall or repeated
    return dict(front=front, safe1=safe1, safeall=safeall,
                any_worst={p:(None if intervals[p]["can_be_absent"] else intervals[p]["high"]) for p in front},
                one_order_changes=sum(list(x)!=front for x in one),
                one_set_changes=sum(set(x)!=set(front) for x in one), repeat_eligible=repeated)


def summarize(bank, roster, horizon):
    counts=Counter(trajectories=len(bank),projects=len({r[1] for r in roster.values()}),
                   tasks=len({r[0] for r in roster.values()}))
    groups=defaultdict(Counter)
    bytrace, witnesses = {}, []
    counts["source_events"]=sum(map(len,bank.values()))
    for sid,seq in sorted(bank.items()):
        bytrace[sid]=[]
        task,project=roster[sid]
        c=Counter(trajectories=1,empty=int(not seq),nonempty=int(bool(seq)),source_events=len(seq),
                  sequences_over9=int(len(seq)>9),sequences_over16=int(len(seq)>16))
        for right in range(len(seq)):
            left=max(0,right+1-horizon)
            row=screen(seq,left,right)
            bytrace[sid].append(row)
            gap=set(row["safe1"])-set(row["safeall"])
            if gap:
                witnesses.append(dict(trajectory=sid,task=task,project=project,left=left,right=right,
                                      original=row["front"],lost=sorted(gap)))
            c.update(dict(windows=1,over9=right-left+1>9,two_free=right-left>=2,
                          two_free_files=len(row["front"]) if right-left>=2 else 0,
                          repeat_eligible=row["repeat_eligible"],initial=len(row["front"]),safe_one=len(row["safe1"]),
                          safe_all=len(row["safeall"]),loss_files=len(gap),loss_windows=bool(gap),
                          set_changes=row["one_set_changes"],order_changes=row["one_order_changes"],
                          single_masks=right-left,one_order_windows=bool(row["one_order_changes"]),
                          one_set_windows=bool(row["one_set_changes"]),arbitrary_exit_windows=len(row["safeall"])<len(row["front"])))
        groups[task].update(c)
    # Source coverage includes trajectories with no events.
    for g in groups.values():
        counts.update({k:v for k,v in g.items() if k not in ("trajectories","source_events")})
    counts["max_sequence"]=max(map(len,bank.values()),default=0)
    affected={w["trajectory"] for w in witnesses}
    counts["loss_tasks"]=len({roster[s][0] for s in affected})
    counts["loss_projects"]=len({roster[s][1] for s in affected})
    counts["nonempty_tasks"]=sum(bool(v["nonempty"]) for v in groups.values())
    counts["two_free_tasks"]=sum(bool(v["two_free"]) for v in groups.values())
    counts["repeat_eligible_tasks"]=sum(bool(v["repeat_eligible"]) for v in groups.values())
    counts["over9_tasks"]=sum(bool(v["over9"]) for v in groups.values())
    task_fractions=[c["loss_windows"]/c["windows"] for c in groups.values() if c["windows"]]
    return dict(counts=dict(counts),macro_over_tasks_with_windows=sum(task_fractions)/len(task_fractions) if task_fractions else None,
                sequences=dict(sorted(Counter(map(len,bank.values())).items())),witnesses=witnesses), bytrace


def main(verify):
    seal=load(HERE/"seal.json")
    for name in ("roster.json.gz", "events.json.gz"):
        assert digest((HERE/name).read_bytes())==seal["files"][name]
    all_bank,ledger=load(HERE/"events.json.gz"),load(HERE/"roster.json.gz")
    out, rows={},{}
    for run in (0,1):
        selected={s:v for s,v in ledger.items() if v["archive_run"]==run}
        roster={s:(v["task"],v["project"]) for s,v in selected.items() if v["status"]=="included"}
        bank={s:all_bank[s] for s in roster}
        summary,raw=summarize(bank,roster,16)
        sensitivity,small=summarize(bank,roster,9)
        shifted=Counter()
        for s in raw:
            for a,b in zip(raw[s],small[s],strict=True):
                shifted.update(dict(base_changed=a["front"]!=b["front"],budget1_changed=set(a["safe1"])!=set(b["safe1"]),
                                    unlimited_changed=set(a["safeall"])!=set(b["safeall"]),
                                    gap_changed=(set(a["safe1"])-set(a["safeall"]))!=(set(b["safe1"])-set(b["safeall"]))))
        parser=Counter()
        for val in selected.values():
            parser.update(val.get("counts",{}))
        out[str(run)]=dict(H16=summary,H9=sensitivity,H16_vs_H9=dict(shifted),projection=dict(parser))
        rows[str(run)]=raw
    for label,source in (("SWE-agent","transfer/swe-agent.json.gz"),("MiMo-initial","reachability/mimo.json.gz"),
                         ("MiMo-heldout","reachability/new-mimo.json.gz"),("SWEContextBench","reachability/swe.json.gz")):
        bank=load(R69/source)
        # These comparison panels have different task metadata. Retain the trajectory as grouping unit.
        summary,_=summarize(bank,{s:(s,s) for s in bank},16)
        keep=("trajectories","empty","nonempty","source_events","max_sequence","windows","two_free","over9",
              "repeat_eligible","initial","safe_one","safe_all","loss_files","loss_windows","one_order_windows","one_set_windows")
        out.setdefault("comparators",{})[label]={k:summary["counts"].get(k,0) for k in keep}
    save("results.json",out,verify)
    save("rows.json.gz",rows,verify)
    for run in ("0","1"):
        print(run,out[run]["H16"]["counts"],out[run]["H16_vs_H9"])


if __name__=="__main__":
    main("--verify" in sys.argv)
