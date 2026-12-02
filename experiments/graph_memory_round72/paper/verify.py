"""Verify the figures, evidence values and delivered four-page PDF without timing a new experiment."""
import argparse
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import pymupdf
from PIL import Image,ImageChops
from figure import CROP

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
FILES=("slots/summary.json","slots/second.py","slots/reduction.json.gz","runnerup/results.json","order_codec/results.json",
       "paths/results.json","sql/results.json","sql/audit.json","smt/results.json","demo/scenes.json","demo/exact-position.html",
       "demo/verification.json","demo/preview-desktop.png","paper/interface.png","paper/paper.tex")
def sig(data):return sha256(data).hexdigest()
def get(path):
    raw=(ROUND/path).read_bytes()
    return json.loads(gzip.decompress(raw) if path.endswith(".gz") else raw)

def evidence(tex):
    assert "when the latest block stayed pinned and optional searches could be withdrawn independently" in tex
    assert "drafted the abstract and Sections~I--VII" in tex and "Final human review" in tex
    assert "U-$k$Ranks" in tex and "10.1109/ICDE.2007.367935" in tex
    totals=get("slots/summary.json")
    for run,n,rule,hi,ok,windows in [(2,487,"independent",1749,1591,108),(3,435,"independent",1136,1021,83),(4,451,"independent",1225,1107,80),(3,435,"grouped",1017,900,87),(4,451,"grouped",1114,976,99)]:
        row=totals[f"{run}/{rule}"]["common"]
        assert [row[k] for k in ("windows","interval_second","exact_second","windows_with_holes")]==[n,hi,ok,windows]
        fmt=f"{run} / {rule} & {n} & {hi:,} & {ok:,} & {windows}"
        assert fmt in tex
    reductions=get("slots/reduction.json.gz");assert [reductions[k] for k in ("instances","worlds")]==[304,12576]
    assert all(r["width"]==7 for r in reductions["records"])
    support=get("runnerup/results.json");ind=[v["counts"] for k,v in support["panels"].items() if k.endswith("/independent")]
    assert [sum(v[t] for v in ind) for t in ("eligible_targets","second","shared_rank_evaluations","oracle_worlds")]==[5744,1150,707,157477]
    assert support["synthetic"]["minimal_size"]["2"]==7 and support["synthetic"]["counts"]["histories"]==500
    smt=get('smt/results.json'); assert len(smt['outcomes'])==40 and sum(v['sat'] for v in smt['outcomes'].values())==35
    for mode,expect in [('gray',[23.25,125.51]),('coalition',[35.20,91.70]),('z3',[584.05,1501.91])]:
        assert all(abs(a-b)<.011 for a,b in zip(smt['summary']['bound/all/'+mode]['total_us'],expect))
    codec=get("order_codec/results.json")["panels"]["all/session"];assert [codec[k] for k in ("records","ordered_exact","optimized")]==[308,18207,18206]
    names=get("paths/results.json")["summaries"]
    assert [names["all/"+k]["bytes"] for k in ("standalone/raw","standalone/exact","shared/raw","shared/exact")]==[78172,50370,78378,78143]
    sql=get("sql/results.json")
    for name,p in {"Varint/full":"varint_raw","Varint/exact":"varint_exact","Ordered/full":"ordered_raw","Ordered/exact":"ordered_exact"}.items():
        r=sql["systems"][p]
        row=f'{name} & {r["bytes"]:,} & {r["build_ms"]:.2f} & {r["top_db"]["p50_us"]:.1f}/{r["top_db"]["p95_us"]:.1f} & {r["second_db"]["p50_us"]:.1f}/{r["second_db"]["p95_us"]:.0f}'
        assert row in tex,row
    a=get("sql/audit.json");assert (a["sessions"],a["worlds"],a["top3_checks"],a["second_set_checks"])==(308,95821,191642,616)
    scenes=get("demo/scenes.json");examples=[]
    for s in scenes:
        maps={}
        for mask in range(1<<len(s["events"])):
            if mask&s["fixed"]!=s["fixed"]:continue
            scores={};last={}
            for j,row in enumerate(s["events"]):
                if mask&1<<j:
                    for idx,p in enumerate(row):
                        scores[p]=scores.get(p,0)+Fraction(1,len(row));last[p]=(j,-idx)
            ranking=sorted(scores,key=lambda p:(scores[p],last[p]),reverse=True)
            maps[str(mask)]=dict(rank=ranking.index(s["file"])+1 if s["file"] in ranking else None,top3=ranking[:3])
        examples.append(maps)
    assert [r["rank"] for r in examples[0].values()]==[3,1] and examples[1]["3"]["top3"]==[2,7,9]
    assert [r["rank"] for r in examples[2].values()]==[None,4,6,1]
    assert get("demo/verification.json")["html_sha256"]==sig((ROUND/"demo/exact-position.html").read_bytes())
    return examples

def verify(render):
    tex=(HERE/"paper.tex").read_text("utf8");examples=evidence(tex)
    with Image.open(ROUND/"demo/preview-desktop.png") as screen, Image.open(HERE/"interface.png") as fig:
        assert ImageChops.difference(screen.convert("RGB").crop(CROP),fig).getbbox() is None
    d=pymupdf.open(HERE/"paper.pdf");assert len(d)==4 and d.metadata["author"]=="Working draft, authorship pending"
    want=set(re.findall(r"\\href\{(https://[^}]+)",tex));got=set();pages=[];out=HERE/".preview"
    if render:out.mkdir(exist_ok=True)
    for i,p in enumerate(d,1):
        words=p.get_text("words");assert 280<len(words)<1100
        assert list(p.rect)==[0,0,612,792] and all(x[0]>42 and x[2]<570 and x[1]>30 and x[3]<735 for x in words)
        assert len(p.get_images())==int(i==2)
        got.update(x["uri"] for x in p.get_links() if x.get("uri"))
        raster=p.get_pixmap(matrix=pymupdf.Matrix(1.4,1.4),alpha=False)
        if render:raster.save(out/f"page-{i}.png")
        pages.append(dict(words=len(words),raster=sig(raster.samples),bottom=round(max(w[3] for w in words),1)))
    assert want==got and len(got)==9 and "https://cs.uwaterloo.ca/~ilyas/papers/SolimanICDE2007.pdf" in got
    assert "Overfull \\hbox" not in (HERE/"paper.log").read_text(encoding="utf8",errors="replace") if (HERE/"paper.log").exists() else True
    return dict(pages=pages,links=sorted(got),input_sha={f:sig((ROUND/f).read_bytes()) for f in FILES},
        pdf_sha=sig((HERE/"paper.pdf").read_bytes()),size=(HERE/"paper.pdf").stat().st_size,examples=examples)

if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--render",action="store_true");cli.add_argument("--verify",action="store_true");a=cli.parse_args()
    res=verify(a.render);path=HERE/"verification.json"
    if a.verify:assert res==json.loads(path.read_bytes())
    else:path.write_text(json.dumps(res,sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
    print(res["pdf_sha"],res["pages"])
