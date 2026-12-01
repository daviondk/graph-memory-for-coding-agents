"""Cross-check comparisons against sealed run data and validate the deliverable inventory."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
SEAL="artifact-digests.json"


def read(name):
    return json.loads((HERE/name).read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def metrics():
    points={}
    for prefix in ("","new-","confirm-"):
        points.update(read("point_refill/"+prefix+"results.json"))
    groups={key.split("/")[0] for key in points}
    assert len(groups)==6
    assert sum(points[f"{g}/1024/12/threats"]["total"]["queries"] for g in groups)==4758
    for g in groups:
        for cap in (1024,4096):
            for depth in (8,12):
                p=f"{g}/{cap}/{depth}/"
                assert points[p+"threats"]["total"]["wire"]<points[p+"frontier"]["total"]["wire"]
    for g,answers,io,rpcs,sql,wins in [
        ("new",756,[10064,9420,9728,10460],[295,293,293,325],[49670,41150,44718,51652],5),
        ("confirmation",733,[9194,8415,8563,9659],[282,278,272,340],[35086,27727,29341,44318],4)]:
        arms=[points[f"{g}/1024/12/{m}"] for m in ("frontier","threats","all_touched","one_query")]
        assert all(obj["total"]["queries"]==answers for obj in arms)
        for field,values in (("wire",io),("calls",rpcs),("sql_bytes",sql)):
            assert [obj["total"][field] for obj in arms]==values
        by_project=[arms[0]["projects"][n]["wire"]-p["wire"] for n,p in arms[1]["projects"].items()]
        assert sum(v>0 for v in by_project)==wins and min(by_project)==0
    intervals=read("intervals/confirm-results.json")
    arms=[intervals["confirmation/1024/8/"+m]["total"] for m in ("threats","interval_only","birth_only","both","placebo")]
    assert [a["wire"] for a in arms]==[8046,8019,7968,7955,8126]
    assert (arms[3]["calls"],arms[3]["known_at_birth"],arms[3]["excluded_by_lower_bound"])==(308,276,16)
    assert read("intervals/minimality.json")["counts"]["admissible_worlds"]==240000
    assert read("point_refill/finite-checks.json")["counts"]["second_queries"]==497664
    assert read("point_audit/audit.json")["totals"]["queries"]==12096
    assert read("server_index/audit.json")["checks"]["verified_server_exchanges"]==3528
    assert read("observed_returns/audit.json")["checks"]==dict(
        original_windows=33,supported_windows=20,matched_ordered_ranks=198,
        matched_exchanges=48,cross_task_same_path=0)
    width=read("adaptive_width/external/results.json")["groups"]
    assert width["external/1024/adaptive"]["wire"]==10267
    assert width["external/4096/adaptive"]["wire"]==9168
    op=read("operating_cost/results.json")["panels"]
    assert op["new/1024"]["point12_map_crossover"]=="6072/17"
    assert op["confirmation/1024"]["point12_map_crossover"]=="2811/20"
    ms=read("operating_cost/latency-results.json")
    for block in range(3):
        for delay in (0,4):
            left=ms[f"{block}/{delay}/threats12"]
            right=ms[f"{block}/{delay}/full_map"]
            assert (left["calls"],right["calls"],left["application_bytes"],right["application_bytes"])==(278,258,8415,11226)
            assert (left["online_ns"] < right["online_ns"]) == (delay==0)
    quality=read("quality/results.json")["all"]["pooled"]
    assert (quality["n"],quality["targets"],quality["unseen"])==(1489,4679,451)
    for method,percent in (("graph",62.82),("anchor8",63.53),("freq32",52.92)):
        assert round(100*quality["methods"][method]["recall"],2)==percent
    assert read("quality/audit.json")["matched_physical_rank_digests"]==24
    contrasts=read("query_frequency/contrasts.json")
    for group,n,sparse,dense in (("new",75,35,60),("confirmation",70,54,62)):
        result=contrasts[group+"/1024/12"]
        assert result["T"]["queries"]==result["B[T]"]["queries"]==n
        assert (result["T"]["saved_bytes"],result["B[T]"]["saved_bytes"])==(sparse,dense)
    fresh=read("online_ranking/fresh-results.json")["B"]["all"]
    assert fresh["pooled"]["n"]==382
    for m,percent in (("adaptive",73.70),("anchor8",74.99),("graph",68.78),("blend25",74.18)):
        assert round(100*fresh["equal_projects"][m]["recall"],2)==percent
    assert (fresh["paired"]["anchor8"]["win"],fresh["paired"]["anchor8"]["loss"])==(1,4)
    assert read("online_ranking/transfer.json")["chosen"]=="blend25"
    assert digest(HERE/"rank_panel/events.json.gz")=="30172e17a423ca94c4c6ef97da34e5cb33ebd11b5515af2a91536b559b91cfdc"
    cost=read("retention_cost/results.json")["totals"]
    for prefix,total in (("common",126976),("owned",110592)):
        long,short=(cost[prefix+"/"+m] for m in ("full","last8"))
        assert long["queries"]==short["queries"]==382
        assert long["final"]["file_bytes"]==short["final"]["file_bytes"]==total
        assert (long["reads"]["primary_bytes"],short["reads"]["primary_bytes"])==(71652,14490)
        assert long["reads"]["prior_bytes"]==short["reads"]["prior_bytes"]==17149
    repeat=read("point_refill/repeat.json")
    assert len(repeat)==6 and sum(n for _,n,_ in repeat.values())==96
    pres=read("prefetch/results.json")["65536"]
    d,s=(pres[m]["metrics"] for m in ("demand","singleton"))
    assert (d["demand_misses"],s["demand_misses"],s["all_bytes"]-d["all_bytes"])==(421,390,12905)
    assert read("prefetch/physical.json")["checked_sessions_arms"]==2268
    live=read("prefetch/cross-results.json")["panels"]
    for arm in ("mru/all","singleton/all"):
        row=live[arm]
        assert (row["n"],row["hit"],row["input"],row["output"],row["opens"])==(18,18,12844,234,12)
    assert live["singleton/all"]["extra_speculative_read_bytes"]==4107


def assets():
    demo=read("demo/verification.json")
    assert demo["exact_rank_matches"]==demo["priority_settings"]==99
    with ZipFile(HERE/"demo/candidate.zip") as bundle:
        assert bundle.testzip() is None
        for n in bundle.namelist():
            assert bundle.read(n)==(HERE/"demo"/n).read_bytes(),n
    video=read("walkthrough/verification.json")
    assert digest(HERE/"walkthrough/walkthrough.mp4")==video["file_sha256"]
    assert float(video["ffprobe"]["format"]["duration"])<300 and (HERE/"walkthrough/walkthrough.mp4").stat().st_size<50_000_000
    for name,value in read("prefetch/artifact-seal.json").items():
        assert digest(HERE/"prefetch"/name)==value,name
    manuscript=read("manuscript/verification.json")
    assert manuscript["pages"]==4 and manuscript["paper_sha256"]==digest(HERE/"manuscript/paper.pdf")
    assert manuscript["source_sha256"]==digest(HERE/"manuscript/paper.tex")
    for path in [*HERE.rglob("*.md"),REPO/"docs/progress-report-r62.md"]:
        for target in re.findall(r"\[[^\]\n]+\]\(([^)\s]+)\)",path.read_text(encoding="utf-8-sig")):
            if "://" in target or target.startswith(("#","mailto:")):
                continue
            assert (path.parent/target.split("#",1)[0]).exists(),(path.name,target)


def manifest(write):
    names=subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE).decode().split("\0")
    manifest={n:digest(HERE/n) for n in sorted(names) if n and n!=SEAL}
    assert len(manifest)>=120
    if write:
        (HERE/SEAL).write_bytes((json.dumps(manifest,indent=2)+"\n").encode())
    else:
        assert manifest==read(SEAL)
    print(len(manifest),"tracked artifacts", "sealed" if write else "verified")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seal",action="store_true")
    parser.add_argument("--manifest",action="store_true")
    args=parser.parse_args()
    # Write the digest inventory before checking the report's link to it.
    if args.seal:
        manifest(True)
    metrics()
    assets()
    if args.manifest:
        manifest(False)
    print("Validated the reported contrasts, archived evidence and local links.")
