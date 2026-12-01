"""Verify the typeset measurements against the research corpus, SQLite replay and serving receipts."""
import argparse
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time
import unicodedata
from urllib.request import Request, urlopen
from io import BytesIO
from zipfile import ZipFile
import fitz

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND/"demo"))
import serve

def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)

def put(p,x,verify):
    if verify: assert read(p)==x,p
    else:p.write_text(json.dumps(x,indent=2,sort_keys=True)+"\n","utf8",newline="\n")

def compact(z):
    return re.sub(r"\s+","",re.sub(r"\\textbf\{([^}]+)\}",r"\1",z))

def audit():
    src=(HERE/"paper.tex").read_text("utf8")
    compressed=compact(src)
    doc=fitz.open(HERE/"paper.pdf")
    pdf=unicodedata.normalize("NFKC"," ".join(pg.get_text() for pg in doc))
    assert len(doc)==4 and all(tuple(p.rect)==(0,0,612,792) for p in doc)
    words=[pg.get_text("words") for pg in doc]
    assert min(len(x) for x in words)>300
    assert all(pg.rect.contains(fitz.Rect(*w[:4])) for pg,s in zip(doc,words) for w in s)
    assert "Working draft" in pdf and "affiliations pending" in pdf and "OpenAI Codex" in pdf and "??" not in pdf
    fonts={font[0] for pg in doc for font in pg.get_fonts()}
    assert all(doc.extract_font(i)[-1] for i in fonts)
    links=sorted(set(re.findall(r"\\href\{(https://[^}]+)",src)))
    embedded=sorted({x["uri"] for pg in doc for x in pg.get_links() if x.get("uri")})
    assert links==embedded and len(links)==11
    results=read(ROUND/"issue_read"/"results.json.gz")
    ranks={}
    for arm in ("native","direct","direct_history","history","first_history","placebo","fixed_direct","fixed_direct_history"):
        r=results["metrics"][arm]
        vals=[f"{100*r['Recall@5']:.2f}",f"{100*r['Recall@20']:.2f}",f"{r['MRR']:.4f}".lstrip("0")]
        assert "&"+"&".join(vals)+r"\\" in compressed and all(x in pdf for x in vals)
        ranks[arm]=vals
    prim=results["primary_and_controls"]["direct_history-direct"]
    values=[f"{100*x:.2f}" for x in (prim["query"],*prim["ci"],prim["projects"],*prim["project_ci"])]
    assert all(x in src for x in values)
    observed=results["mechanism"]
    for k in ("bytes","full_tree_paths","retained_slots","direct_anchors","graph_queries"):
        assert f"{observed[k]:,}" in pdf
    audit=read(ROUND/"demo"/"check.json")
    for k in ("unmodified_full_rankings","withdrawal_subsets_checked"):
        assert str(audit[k]) in pdf
    live={}
    with closing(serve.connection()) as db:
        for q,p,expected in (("Mongoose/17","lib/query.js",[810,3,5]),("Mongoose/19","lib/model.js",[19,21,3]),
                              ("Express/20","lib/response.js",[3,8,13])):
            order=[]
            for mode in ("native","direct","direct_history"):
                seen=serve.inspect(db,q,mode,set(),True)
                order.append(next(v["rank"] for v in seen["evaluation"]["targets"] if v["path"]==p))
            assert order==expected
            live[q]=order
            if q=="Mongoose/17":
                imp=next(x["id"] for x in seen["imports"] if x["path"]==p)
                withdrawn=serve.inspect(db,q,"direct_history",{imp},True)
                assert withdrawn["evaluation"]["targets"][0]["rank"]==812
                live[q].append(812)
    store=read(ROUND/"storage"/"results.json")["public"]
    transfer=read(ROUND/"storage"/"transfer"/"results.json")["panels"]["disjoint"]["explicit"]["all"]
    serve_cost={}
    for k in ("id","paths","stream","hybrid"):
        nums=[f"{store['pools'][g]['all']['median_panel_ms'][k]['median']:.3f}".lstrip("0") for g in ("base06","base4")]
        nums.append(f"{transfer['panel_ms'][k]['median']:.4f}".lstrip("0") if k!="hybrid" else "---")
        assert "&"+"&".join(nums)+r"\\" in compressed and all(v in pdf for v in nums if v!="---")
        serve_cost[k]=nums
    for m in ("id","paths"):
        assert f"{store['sizes'][m]['bytes']/2**20:.2f}" in src
    assert store["bases"]==218 and transfer["n"]==69
    channels={}
    reader=read(ROUND/"reader"/"results.json")
    reader_hits=[reader["metrics"][m]["hits"] for m in ("direct","direct_history","native","fixed_direct")]
    assert reader_hits==[19,20,21,21]
    for z in reader["paired"]["direct_history-direct"]["micro"]["ci95"]:
        assert f"{100*abs(z):.2f}" in src
    for cohort in ("development","external"):
        rank=read(ROUND/"combined"/f"{cohort}-results.json")
        panel=rank["cuts"]["all"]
        counts=[panel["metrics"][k]["hit3"] for k in ("combined","search","imports","base","placebo")]
        assert all(str(x) in src for x in counts[:4]) and str(panel["n"]) in src
        channels[cohort]=[panel["n"],*counts]
        if cohort=="external":
            signs=read(ROUND/"combined"/"inference.json")["external"]["search"]
            assert (signs["positive"],signs["zero"],signs["negative"])==(4,7,0)
            assert f'p={signs["p_two_sided"]:.3f}' in src and "Four repositories gained and seven tied" in src
            coverage=read(ROUND/"combined"/"audit.json")["external"]
            assert coverage["missed_individual_union"]==coverage["unique_to_combination"]==0
            paired=rank["repo"]["search"]
            assert paired["wins"]==5 and paired["losses"]==0 and counts[-1]==95
            for z in [paired["delta"],*paired["ci"],*rank["repo"]["placebo"]["ci"]]:
                assert f"{abs(100*z):.2f}" in src
        retained=read(ROUND/"combined"/f"{cohort}-retention.json")
        channels[cohort].append(retained["sums"]["stale"]["hit3"])
        assert str(channels[cohort][-1]) in src
        if cohort=="external":
            assert retained["sums"]["stale_search"]["hit3"]==96
            assert "96 of 179" in src
            for z in retained["fresh_vs"]["stale_search"]["ci"]:
                assert f"{100*abs(z):.2f}" in src
    return dict(pages=len(doc),fonts_embedded=len(fonts),external_uris=links,words_per_page=[len(x) for x in words],
                pdf_sha256=sha256((HERE/"paper.pdf").read_bytes()).hexdigest(),localization_table=ranks,
                primary_and_project_intervals=values,live_positions=live,serving_table=serve_cost,
                navigation_counts=channels,reader_hits=reader_hits)

def web_records(links):
    data={}
    for u in links:
        if u.startswith("https://doi.org/"):
            ep="https://api.crossref.org/works/"+u.removeprefix("https://doi.org/")
        elif u.startswith("https://github.com/"):
            base="https://github.com/daviondk/graph-memory-for-coding-agents/tree/"
            rest=u.removeprefix(base)
            ref,folder=rest.split("/experiments/",1)
            ep="https://raw.githubusercontent.com/daviondk/graph-memory-for-coding-agents/"+ref+"/experiments/"+folder+"/README.md"
        else:ep=u
        for retry in range(3):
            try:
                request=Request(ep,headers={"User-Agent":"Research-Artifact-Verification/1"})
                with urlopen(request,timeout=18) as res: body=res.read(); status=res.status
                break
            except OSError:
                if retry==2:raise
                time.sleep(2**retry)
        assert status==200
        record=dict(endpoint=ep,status=status)
        if "api.crossref.org" in ep:
            r=json.loads(body)["message"]
            assert r["DOI"].lower()==u.removeprefix("https://doi.org/").lower()
            record["registered_title"]=r["title"][0]
        if "arxiv.org/abs/" in ep:
            page=body.decode("utf8","replace")
            title=re.search(r'<meta name="citation_title" content="([^"]+)',page)
            assert title
            record["registered_title"]=title[1]
        if "raw.githubusercontent.com" in ep:
            assert b"first-read-memory.zip" in body
            package_url=ep.rsplit("/",1)[0]+"/first-read-memory.zip"
            with urlopen(package_url,timeout=18) as res: package=res.read()
            with ZipFile(BytesIO(package)) as z:
                assert {"serve.py","evidence.sqlite","index.html","navigation.html"}.issubset(z.namelist())
                page=z.read("navigation.html")
                assert all(x.encode() in page for x in ("Search since read","Imports from first read","Reveal next open"))
            record["verified_package_sha256"]=sha256(package).hexdigest()
        data[u]=record
    return data

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true");cli.add_argument("--links",action="store_true")
    args=cli.parse_args();facts=audit();put(HERE/"verification.json",facts,args.verify)
    if args.links:put(HERE/"links.json",web_records(facts["external_uris"]),args.verify)
    print(facts["pages"],"pages;",facts["fonts_embedded"],"embedded font objects;",len(facts["external_uris"]),"external links; numeric checks passed.")
