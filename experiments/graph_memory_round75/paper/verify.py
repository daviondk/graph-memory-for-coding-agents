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
    for label,title in [("all","All"),("unreachable","Unreachable"),("changeable","Changeable"),("already_second","Already second")]:
        r=fresh[label];printed(title+" & "+" & ".join(f"{r[v]:,}" for v in ("files","full_bfs","directed_bfs")))
    for col,name in [("directed_less","15,859"),("equal","14,210"),("directed_more","2")]:
        assert fresh["all"][col]==int(name.replace(",",""))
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
    cold=R75/"cold";panel=load(cold/"results.json")
    assert [panel[k] for k in ("queries","distinct_tasks","total_oracle_worlds")]==[76,36,53415]
    times=load(cold/"times.json.gz")["times"]
    groups=defaultdict(list)
    for season,identifier,method,t in times:groups[(identifier,method)].append(Fraction(t,1000))
    assert len(groups)==76*5 and all(len(v)==6 for v in groups.values())
    for method,title in [("directed","Current-rank BFS"),("cardinality","Incremental cardinality layers"),
                         ("target_bits","Target-specific bit slices"),("all_bits","All-file bit slices with early checks")]:
        values=[median(v) for (_,alg),v in groups.items() if alg==method]
        match=re.search(re.escape(title)+r" & ([\d.]+) & ([\d.]+)",tex)
        assert match and all(abs(obs-Fraction(expected))<=Fraction(5,1000) for obs,expected in
                             zip((median(values),percentile95(values)),match.groups()))
    d=panel["panels"]["all"]["paired_directed_minus_cardinality_us"]
    assert d["wins"]==44 and round(d["p50"],1)==-.8
    hard=panel["panels"]["not_resolved_by_shortcut"]
    assert hard["n"]==21 and panel["panels"]["common_shortcut"]["n"]==55
    for method,v in [("directed",340.4),("cardinality",1261.8)]: assert abs(hard["timing"][method]["p95_us"]-v)<.051
    printed("76 queries from 36 tasks","53,415 worlds","44 of 76","-0.8","340.4","1,261.8")
    return {"scope_cases":cnt["files"],"changeable":cnt["changeable"],"strong_misses":cnt["strong_misses"],
            "bfs_popped":[fresh["all"]["full_bfs"],fresh["all"]["directed_bfs"]],"cold_cases":panel["queries"],
            "cold_raw_runs":len(times),"case_ranks":[frames[m]["target_rank"] for m in "7645"]}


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
    rendered=" ".join(body);assert all(t in rendered for t in ("1,132","5,998,916","519,155","255.06","LineageX","GQBE","Codex"))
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
