"""Reconcile manuscript tables against receipts, and inspect PDF pages, artwork and links."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
import gzip
import hashlib
import json
from pathlib import Path
import re
import pymupdf
from PIL import Image, ImageChops

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
DIGESTS={}


def read(name):
    blob=(ROOT/name).read_bytes()
    DIGESTS[name]=hashlib.sha256(blob).hexdigest()
    return json.loads(gzip.decompress(blob) if name.endswith(".gz") else blob)


def number(x,decimals):
    return format(Decimal(str(x)).quantize(Decimal(1).scaleb(-decimals),rounding=ROUND_HALF_UP),"f")


def main(render):
    tex=(HERE/"paper.tex").read_text(encoding="utf-8")
    def row(label,values):
        assert label+" & "+" & ".join(map(str,values))+r"\\" in tex,label
    data=read("reachability/results.json")
    new=read("reachability/transfer-results.json")
    sweep=[data["swe"]["w16-k3"],data["mimo"]["w16-k3"],new["w16-k3"]]
    for label,key in [("Endpoints","windows"),("Distinct files, summed","all_files"),
                      ("Reachable files, summed","winner_files"),("All event--file links","full_links"),
                      ("Links to reachable files","winner_links"),("Omissions by list heads","head_missing"),
                      ("Omissions by latest mention","latest_missing")]:
        row(label,[f"{s[key]:,}" for s in sweep])
    assert [sweep[0]["inexact_head"],sweep[0]["inexact_latest"]]==[5,2]
    banks=[read("reachability/"+k+".json.gz") for k in ("swe","mimo","new-mimo")]
    row("Episodes with searches",[sum(map(bool,b.values())) for b in banks])
    assert [max(map(len,b.values())) for b in banks]==[9,7,2]
    fixed=read("reachability/timing-summary.json")
    cases=[fixed[k] for k in ("real-9","uniform-8","uniform-128")]
    for name,key in [("Enumerate all masks","exhaustive"),("Rerank canonical masks","canonical"),
                     ("Inverted bit postings","postings"),("Incremental intersection","intersection")]:
        row(name,[number(q["median_us"][key],2) if key in q["median_us"] else "---" for q in cases])
    row("Reachable / distinct files",[f"{q['winners']}/{q['unique']}" for q in cases])
    e=read("reachability/audit.json")["counts"]
    assert [e[k] for k in ("trials","masks","head_incorrect","latest_incorrect")]==[718,28817,46,45]
    suff=read("suffix/results.json")
    for v in [suff["swe/all"][m]["total_ms"] for m in ("deadlines","suffixes","rebuild")]+[
            suff["swe/all"][m]["read_ms"] for m in ("deadlines","suffixes")]+[
            suff["uniform-64/all"][m]["total_ms"] for m in ("deadlines","suffixes")]:
        assert number(v,3) in tex
    assert suff["swe/all"]["rebuild"]["queries"]==591 and suff["swe/all"]["rebuild"]["updates"]==283
    assert suff["uniform-64/all"]["rebuild"]["queries"]==14368
    packed=read("packed/results.json")
    for label in ("topics-64/all/bits","topics-64/all/lists","swe/all/bits"):
        for method in ("buckets","each_start"):
            assert number(packed[label]["plans"][method]["total_ms"],2) in tex
    assert packed["topics-64/all/lists"]["file_ids_returned"]==618933
    assert packed["topics-64/all/bits"]["queries"]==14368
    codec=read("codec/results.json")
    swe=codec["swe"]
    for title,key in [("Original events","raw"),("Length on every event","exceptions"),
                      ("Tag on exceptions","tagged"),("All answers plus source","answers_raw")]:
        plan=swe[key]
        assert (plan["all"]["n"],plan["point"]["n"])==(591,1076)
        row(title,[plan["db_bytes"]//1024,plan["all"]["p95_us"],plan["point"]["p95_us"]])
    assert swe["tagged"]["marked_events"]==3 and swe["tagged"]["events"]==283
    assert (swe["raw"]["payload"],swe["tagged"]["overhead"])==(1568,17)
    assert swe["tagged"]["payload"]==swe["raw"]["payload"]+17
    assert "17 bytes to the 1,568-byte payload" in tex and "3 of 283 events" in tex
    lossless=read("lossless/results.json")
    assert lossless["swe"]["plans"]["exceptions"]["pairs"]==4
    assert lossless["swe"]["plans"]["exceptions"]["events_with_pairs"]==3
    assert "Four pairs, three lengths and three tags" in tex
    topics=codec["topics"]
    assert (topics["tagged"]["marked_events"],topics["tagged"]["events"])==(254,256)
    assert "254 of 256 events" in tex
    for fmt,key in [("{}, {} and {}"+r"\,KiB","db_bytes"),("{}, {} and {}"+r"\,$\mu$s","p95")]:
        plans=[topics[k] for k in ("raw","tagged","answers_raw")]
        vals=[p["db_bytes"]//1024 if key=="db_bytes" else p["all"]["p95_us"] for p in plans]
        assert fmt.format(*vals) in tex
    plan=topics["exceptions"]
    assert (str(plan["db_bytes"]//1024)+r"\,KiB and took "+str(plan["all"]["p95_us"])+r"\,$\mu$s") in tex
    transfer=read("transfer/results.json")["swe-agent"]
    cohort=read("transfer/inputs.json")["swe-agent"]
    assert (cohort["trajectories"],cohort["accepted_events"],cohort["maximum"])==(110,95,4)
    assert "110 SWE-agent trajectories, 95 accepted searches gave 126 very short windows (at most four events)" in tex
    layouts=[transfer[k] for k in ("raw","tagged","answers_raw")]
    assert {p["all"]["n"] for p in layouts}=={126} and {p["db_bytes"] for p in layouts}=={12*1024}
    assert ("{}, {} and {}".format(*(p["all"]["p95_us"] for p in layouts))+r"\,$\mu$s") in tex
    assert transfer["tagged"]["overhead"]==7 and "seven extra payload bytes" in tex
    js=read("demo/enumeration.json")
    assert [sum(v[key] for v in js.values()) for key in ("masks","uniqueWindows","perLatest")]==[8934,691,7990]
    browser=read("demo/browser.json")
    assert browser["blocked_rank"]==2 and browser["combined_rank"]==1 and browser["E48_alone_rank"]==4
    assert browser["rank_after_removing_E48"]==3 and browser["blockers_by_latest"]=={"E106":"F11","E109":"F13"}
    assert browser["html_sha256"]==hashlib.sha256((ROOT/"demo/file-reachability.html").read_bytes()).hexdigest()
    assert browser["javascript_errors"]==browser["network_requests"]==0
    e=read("external/results.json")["groups"]
    assert (e["reachable"]["n"],e["all"]["n"])==(22,203)
    with Image.open(ROOT/"demo/preview.png") as original,Image.open(HERE/"witness.png") as fig:
        assert not ImageChops.difference(original.crop((115,348,1245,777)).convert("RGB"),fig.convert("RGB")).getbbox()
    if render:
        (HERE/".preview").mkdir(exist_ok=True)
    pdf=pymupdf.open(HERE/"paper.pdf")
    assert len(pdf)==4 and pdf.metadata["author"]=="Working draft, authorship pending"
    links=set()
    pages=[]
    for i,page in enumerate(pdf,1):
        words=page.get_text("words")
        assert list(page.rect)==[0,0,612,792] and len(words)>400
        assert all(w[0]>42 and w[2]<570 and w[1]>30 and w[3]<735 for w in words)
        assert "\ufffd" not in page.get_text()
        assert len(page.get_images())==int(i==2)
        links.update(a["uri"] for a in page.get_links() if a.get("uri"))
        bitmap=page.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False)
        if render:
            bitmap.save(HERE/".preview"/f"page-{i}.png")
        pages.append(dict(words=len(words),raster_sha256=hashlib.sha256(bitmap.samples).hexdigest()))
    assert links==set(re.findall(r"\\href\{(https://[^}]+)",tex))
    return dict(pages=pages,source_sha256=DIGESTS,pdf_sha256=hashlib.sha256((HERE/"paper.pdf").read_bytes()).hexdigest(),
                links=sorted(links),dimensions_pt=[612,792])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--render",action="store_true")
    cli.add_argument("--links",action="store_true")
    args=cli.parse_args()
    output=main(args.render)
    dest=HERE/"verification.json"
    if args.verify:
        assert json.loads(dest.read_bytes())==output
    else:
        dest.write_text(json.dumps(output,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    if args.links:
        import requests
        def link_status(url):
            with requests.get(url,timeout=20,stream=True,headers={"User-Agent":"Mozilla/5.0"}) as r:
                status=r.status_code
            match=re.fullmatch(r"https://github.com/([^/]+)/([^/]+)/blob/([0-9a-f]{40})/(.+)",url)
            if match and status in (429,500,502,503,504):
                owner,repo,rev,path=match.groups()
                raw=requests.get(f"https://raw.githubusercontent.com/{owner}/{repo}/{rev}/{path}",timeout=20)
                raw.raise_for_status()
                assert raw.content==(ROOT/"demo/file-reachability.html").read_bytes()
                return url,f"HTML {status}, matching raw file {raw.status_code}"
            return url,status
        with ThreadPoolExecutor(max_workers=4) as threads:
            statuses=dict(threads.map(link_status,output["links"]))
        print(statuses)
        assert all(isinstance(code,str) or 200<=code<300 for code in statuses.values())
    print(output["pdf_sha256"],[p["words"] for p in output["pages"]])
