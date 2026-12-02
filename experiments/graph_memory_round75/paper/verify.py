"""Verify the printed counts, raw timings, rank example, PDF links and rendered pages."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import pymupdf
from PIL import Image, ImageChops
from figure import FIGURES, HERE, R73

R75=HERE.parent


def load(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def percentile95(values):
    s=sorted(values)
    i,r=divmod((len(s)-1)*95,100)
    return s[i]+(s[min(len(s)-1,i+1)]-s[i])*r/100


def evidence(tex):
    def printed(*words):
        assert all(w in tex for w in words),words
    src=R75/"prior"
    q=load(src/"results.json")
    raw=load(src/"per-window.json.gz");cnt=Counter()
    for row in raw:cnt.update(row[-1])
    assert cnt==q["counts"]["all"]
    assert [cnt[k] for k in ("files","unreachable","already_second","changeable","own_reaches","own_and_leaders_reaches",
                              "own_misses_despite_optional_own_group","strong_misses","worlds")]==[
                              30071,24476,2161,3434,348,2302,2239,1132,167444]
    distinct=q["distinct"]["all"]
    assert [distinct[k]["tasks"] for k in ("strong_misses","changeable","all")]==[62,97,108]
    assert [distinct["strong_misses"][k] for k in ("sessions","windows")]==[109,275]
    for key,label in (("own_reaches","Mention the target"),("own_and_leaders_reaches","Mention the target or initial top two"),
                      ("changeable","Current-rank rule / unrestricted")):
        counts=[q["counts"][b][key] for b in ["g<=8","g>=9","all"]]
        printed(label+" & "+" & ".join(f"{n:,}" for n in counts))
    assert load(src/"audit.json")["files"]==cnt["files"]
    printed("1,132","62 of 108 tasks","62 of the 97","109 sessions","275 distinct windows","2,239","3,086","847")
    fresh=load(src/"adaptive-results.json")["counts"]["all"]; summed=defaultdict(Counter)
    for row in load(src/"adaptive-per-window.json.gz"):
        for label,c in row["counts"].items():summed[label].update(c)
    assert summed==fresh
    rivals=R75/"rivals"
    rival_runs=load(rivals/"all-queries.json.gz")
    zero_runs=load(rivals/"zero-queries.json.gz")
    strata=defaultdict(Counter)
    signs=Counter()
    for batch,zero_batch in zip(rival_runs,zero_runs,strict=True):
        assert batch["window"]==zero_batch["window"]
        for row,control in zip(batch["rows"],zero_batch["rows"],strict=True):
            f,d,full_mask,lead_mask,pair_mask,full,leaders,pair=row
            assert control[0]==f and (None if control[1] is None else control[1].bit_count())==d
            for mask in [full_mask,lead_mask,pair_mask]:
                assert (mask is None and d is None) or (mask is not None and mask.bit_count()==d)
            zero=control[2]
            for k in ("all","already_second" if d==0 else "unreachable" if d is None else "changeable"):
                strata[k].update(dict(files=1,full=full,leaders=leaders,zero=zero,pair=pair))
            signs[(pair>zero)-(pair<zero)]+=1
    for label,title in [("all","All"),("unreachable","Unreachable"),("changeable","Changeable"),("already_second","Already second")]:
        d=strata[label]
        assert [d["files"],d["full"],d["leaders"]]==[fresh[label][k] for k in ("files","full_bfs","directed_bfs")]
        printed(title+" & "+" & ".join(f"{d[k]:,}" for k in ("full","leaders","pair")))
    assert strata["all"]["zero"]==298700 and dict(signs)=={-1:8089,0:21939,1:43}
    worst=load(rivals/"examples.json")["largest_gain"]
    choice=worst["first_strictly_smaller"]
    assert (worst["target"],choice["rank"],choice["pair"],choice["pair_ranks"],choice["chosen_mask"])==(45,26,[43,44],[24,25],0)
    assert worst["row"]==[45,None,None,None,None,8192,1984,1]
    guide=load(R75/"exhibit"/"rivals-verification.json")["api"]["case_checks"]["largest_gain"]
    assert guide["pair"]==["43","44"] and not guide["from_pair"] and len(guide["from_leaders"])==4
    assert load(rivals/"examples.json")["largest_loss"]["row"]==[8,None,None,None,None,64,22,35]
    printed("35 states","visits 22","/rivals")
    printed("298,700","8,089","21,939","on 43","rank 26","positions 24 and 25","1,984","8,192")
    ex=load(src/"example.json")
    assert (ex["target_raw"],ex["sid"],ex["minimum_withdrawals"])==(8,3,2)
    frames=ex["frames"]
    assert [frames[m]["target_rank"] for m in "7645"]==[8,6,2,4]
    assert all(next(Fraction(score) for name,score in f["ranking"] if name==ex["target_alias"])==Fraction(1,5) for f in frames.values())
    assert ex["indirect_ranks"]==dict(zip("4567",(3,5,1,3)))
    assert load(R75/"exhibit"/"verification.json")["ranks"]==[8,6,2,4]
    past=load(R73/"bitmap/audit.json")["totals"]
    assert past["second_exists"]==166948 and past["reachable"]==cnt["changeable"]+cnt["already_second"]
    assert sum(len(v["targets"]) for v in load(R73/"position/witnesses.json.gz"))==20251
    view=load(R73/"service/verification.json");labels=view["catalog"]
    assert [labels[s] for s in ("mention","session","window")]==[5958,308,1373]
    assert view["sqlite_bytes"]==765952 and view["oracle"]["named_http_queries_against_exhaustive_masks"]==93
    x=load(R73/"explain/interface-verification.json")
    assert [x[s] for s in ("full_window_witnesses","default_nearest_edits","default_minimum_locks")]==[7104,1,4]
    speed=load(R73/"position/timing-summary.json")
    assert [speed["all/"+m]["total_us"][0] for m in ("gray","forced")]==[93.1,208.1]
    batch=load(R73/"bitmap/summary.json")
    assert [batch["9-15/"+m]["build_us"][0] for m in ("bit_slices","gray")]==[841.8,1443.0]
    assert batch["9-15/bit_slices"]["n"]==4
    original=load(R73/"bitmap_external/results.json")["rows"]
    short=[r for r in original if r["family"] in {"moatless","codestory"} and r["g"]<=8]
    long=[r for r in original if r["family"] in {"moatless","codestory"} and r["g"]>8]
    assert len(short)==13 and all(r["scalar_over_bits"]<1 for r in short)
    assert len(long)==4 and sum(r["scalar_over_bits"]>1 for r in long)==3
    printed("765,952 bytes","20,251 file","166,948 had","7,104","5,958 mentions",
            "93.1","208.1","841.8","1,443.0","three of four long Moatless","thirteen shorter")
    cold=R75/"rivals_cold"
    panel=load(cold/"results.json")
    cases=load(cold/"correctness.json.gz")
    assert len(cases)==76 and len({c["task"] for c in cases})==panel["distinct_tasks"]==36
    assert panel["oracle_worlds"]==53415
    def aggregate(times):
        groups=defaultdict(list)
        for rep,identifier,method,t,*outcome in times:
            groups[identifier,method].append(Fraction(t,1000))
        assert all(len(rr)==6 for rr in groups.values())
        return {key:median(rr) for key,rr in groups.items()}
    times=load(cold/"times.json.gz")["times"]
    med=aggregate(times)
    assert len(med)==len(cases)*3
    for method,title in [("directed","Current top two"),("cardinality","Incremental cardinality layers"),
                         ("min_pair","Minimum-union pair")]:
        values=[t for (i,m),t in med.items() if m==method]
        match=re.search(re.escape(title)+r" & ([0-9.]+) & ([0-9.]+)",tex)
        assert match and all(abs(obs-Fraction(expected))<=Fraction(5,1000) for obs,expected in
                             zip((median(values),percentile95(values)),match.groups()))
    ids=[c["sha"] for c in cases]; hard=[c["sha"] for c in cases if not c["shortcut"]]
    assert len(hard)==21 and sum(med[i,"min_pair"]<med[i,"directed"] for i in ids)==40
    assert [median([med[i,m] for i in hard]) for m in ["min_pair","directed"]]==[Fraction("65.15"),Fraction("61.55")]
    deltas=[]
    for task in {c["task"] for c in cases}:
        keep=[c["sha"] for c in cases if c["task"]!=task]
        pair_p95=percentile95([med[i,"min_pair"] for i in keep])
        lead_p95=percentile95([med[i,"directed"] for i in keep])
        deltas.append((lead_p95-pair_p95,len(cases)-len(keep)))
    assert len(deltas)==36 and min(deltas)==(Fraction("1.385"),14)
    printed("all 36 leave-one-task-out panels","1.39","14 queries")
    z=load(R75/"optimizer"/"raw.json.gz"); zsummary=load(R75/"optimizer"/"results.json")
    assert zsummary["version"]=="4.15.4" and zsummary["unconditional_unknown"]==0
    assert zsummary["raw_sha"]==sha256((R75/"optimizer"/"raw.json.gz").read_bytes()).hexdigest()
    zmed=aggregate(z["times"])
    target={c["sha"]:c["distance"] for c in cases}
    assert len(z["oracle"])==len(target) and set(target)=={c["sha"] for c in z["oracle"]}
    for c in z["oracle"]:
        assert c["status"]==("unsat" if target[c["sha"]] is None else "sat") and c["distance"]==target[c["sha"]]
    for m,t in [("z3","11002.11"),("directed","264.81")]:
        assert abs(percentile95([zmed[i,m] for i in ids])-Fraction(t))<=Fraction(5,1000)
    printed("76 queries from 36 tasks","53,415 worlds","40 of 76","65.15","61.55","11,002.11","264.81")
    return {"scope_cases":cnt["files"],"changeable":cnt["changeable"],"strong_misses":cnt["strong_misses"],
            "bfs_popped":dict(strata["all"]),"cold_cases":len(cases),"cold_raw_runs":len(times),
            "certified_optimizer_cases":len(z["oracle"]),"optimizer_raw_runs":len(z["times"]),
            "case_ranks":[frames[m]["target_rank"] for m in "7645"]}



def check(render):
    tex=(HERE/"paper.tex").read_text("utf8")
    receipt={"claims":evidence(tex)}
    for src,name,box in FIGURES:
        with Image.open(src) as orig,Image.open(HERE/name) as image:
            assert ImageChops.difference(orig.convert("RGB").crop(box),image).getbbox() is None
    out=HERE/".preview"
    if render:
        out.mkdir(exist_ok=True)
        subprocess.run(["pdftoppm","-r","110","-png",str(HERE/"paper.pdf"),str(out/"page")],check=True)
    links=set();pages=[];body=[]
    with pymupdf.open(HERE/"paper.pdf") as doc:
        assert len(doc)==4 and doc.metadata["author"]=="Working draft, authorship pending"
        for i,page in enumerate(doc,1):
            words=page.get_text("words")
            assert 330<len(words)<1200 and list(page.rect)==[0,0,612,792]
            assert all(45<w[0] and w[2]<567 and 30<w[1] and w[3]<733 for w in words)
            assert len(page.get_images())==int(i in {2,3})
            body.append(page.get_text())
            links.update(x["uri"] for x in page.get_links() if x.get("uri"))
            pixels=page.get_pixmap(matrix=pymupdf.Matrix(1,1),alpha=False)
            pages.append(dict(words=len(words),lowest=round(max(w[3] for w in words),1),raster_sha256=sha256(pixels.samples).hexdigest()))
    assert links==set(re.findall(r"\\href\{(https://[^}]+)\}",tex)) and len(links)>=12
    rendered=" ".join(body);assert all(t in rendered for t in ("1,132","5,998,916","519,155","81,055","160.85","298,700","11,002.11","LineageX","GQBE","Codex"))
    if (HERE/"paper.log").is_file():
        log=(HERE/"paper.log").read_text("utf8",errors="replace")
        assert "Overfull" not in log and "undefined references" not in log and "Citation" not in log
    receipt.update(pdf_sha256=sha256((HERE/"paper.pdf").read_bytes()).hexdigest(),tex_sha256=sha256((HERE/"paper.tex").read_bytes()).hexdigest(),
                   pages=pages,links=sorted(links),input_images={n:sha256(p.read_bytes()).hexdigest() for p,n,_ in FIGURES})
    return receipt


if __name__=="__main__":
    cli=ArgumentParser();cli.add_argument("--render",action="store_true");cli.add_argument("--verify",action="store_true")
    args=cli.parse_args();out=check(args.render)
    data=(json.dumps(out,sort_keys=True,indent=2)+"\n").encode()
    if args.verify:assert data==(HERE/"verification.json").read_bytes()
    else:(HERE/"verification.json").write_bytes(data)
    print(out["pdf_sha256"],out["pages"])
