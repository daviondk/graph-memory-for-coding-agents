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
ROUND=HERE.parents[1]/'graph_memory_round65'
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
    content_box=fitz.Rect(43,38,569,743)
    assert all(content_box.contains(fitz.Rect(*w[:4])) for page in words for w in page)
    assert "REFERENCES" in doc[-1].get_text().upper() and "[11]" in doc[-1].get_text()
    assert "Working draft" in pdf and "affiliations pending" in pdf and "OpenAI Codex" in pdf and "??" not in pdf
    fonts={font[0] for pg in doc for font in pg.get_fonts()}
    assert all(doc.extract_font(i)[-1] for i in fonts)
    links=sorted(set(re.findall(r"\\href\{(https://[^}]+)",src)))
    embedded=sorted({x["uri"] for pg in doc for x in pg.get_links() if x.get("uri")})
    assert links==embedded and len(links)==12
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
        expected=[counts[i] for i in (3,2,1,0,4)]
        label="Development" if cohort=="development" else "Earlierissues"
        line=label+"("+str(panel["n"])+")&"+"&".join(map(str,expected))
        assert line in compressed
    current=HERE.parent
    new=read(current/"unseen"/"results.json")
    held=new["scopes"]["all"]
    counts=[held["metrics"][m]["hit3"] for m in ("base","imports","search","combined","placebo")]
    assert "Held-outissues("+str(held["n"])+")&"+"&".join(map(str,counts)) in compressed
    channels["held"]=dict(n=held["n"],counts=counts,issues=new["total_issues"],episodes=new["actors_with_targets"],
                          issues_contributing=new["issues_with_targets"],outside=held["not_in_pool"])
    assert channels["held"]==dict(n=175,counts=[90,86,105,101,104],issues=55,episodes=53,issues_contributing=41,outside=30)
    paired=new["clusters"]["repo"]["search"]
    for z in [paired["delta"],*paired["ci95"]]:
        assert f"{abs(100*z):.2f}" in src
    assert (paired["wins"],paired["losses"],paired["ties"])==(0,4,171)
    steps=read(current/"unseen"/"ranks.json.gz")
    lost=[r for r in steps if 0<r["ranks"]["search"]<=3 and not 0<r["ranks"]["combined"]<=3]
    assert len(lost)==4 and all(r["fresh"]==0 and r["real"]==2 for r in lost)
    django=next(r for r in lost if r["issue"]=="django__django-10973")
    assert [django["ranks"][m] for m in ("base","search","combined","placebo")]==[2,2,4,4]
    timeline=read(current/"timeline"/"results.json")["R67-fresh"]
    size={s:timeline["costs"][s]["database_bytes"] for s in ("whole","snapshots")}
    stamps=dict(rows=timeline["costs"]["whole"]["rows"],steps=timeline["states"],traces=timeline["trajectories_with_forecast"])
    timing={s:timeline["timings"]["ordered_ms"][s] for s in ("whole","snapshots")}
    for v in [*stamps.values(),*size.values()]:
        assert f"{v:,}" in src and f"{v:,}" in pdf
    for v in timing.values():
        assert f"{v:.2f}" in src and f"{v:.2f}" in pdf
    assert 4*3*3*stamps["steps"]==timeline["ordered_topk_checks"]
    masks=read(current/"projection"/"results.json.gz")["R67-fresh-3"]
    compacted={policy:{k:masks[policy][k] for k in ("entries","rows","database_bytes","encode_ms","inexact_steps")} for policy in ("full","reuse","joint_only")}
    assert [compacted[k]["entries"] for k in ("full","reuse")]==[489,381]
    assert [compacted[k]["rows"] for k in ("full","reuse")]==[300,299]
    assert all(compacted[k]["database_bytes"]==16384 and compacted[k]["inexact_steps"]==0 for k in ("full","reuse"))
    assert masks["joint_only"]["errors_by_mask"]==[0,0,14,0]
    example=masks["joint_only"]["first_example"]
    assert example["expected"]==[1,9,14] and example["reconstructed"]==[1,2,3]
    assert "(1,9,14)" in compressed and "(1,2,3)" in compressed
    assert all(str(x) in src for x in (489,381,299,14))
    assert all(f"{masks[k]['encode_ms']:.2f}" in src for k in ("full","reuse"))
    temporal=dict(projection=compacted,counts=stamps,bytes=size,ordered_ms=timing)
    return dict(pages=len(doc),fonts_embedded=len(fonts),external_uris=links,words_per_page=[len(x) for x in words],
                pdf_sha256=sha256((HERE/"paper.pdf").read_bytes()).hexdigest(),localization_table=ranks,
                primary_and_project_intervals=values,live_positions=live,serving_table=serve_cost,
                navigation_counts=channels,reader_hits=reader_hits,timeline=temporal)

def web_records(links):
    data={}
    for u in links:
        if u.startswith("https://doi.org/10.4230/"):
            ep="https://api.datacite.org/dois/"+u.removeprefix("https://doi.org/")
        elif u.startswith("https://doi.org/"):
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
        if "api.datacite.org" in ep:
            r=json.loads(body)["data"]["attributes"]
            assert r["doi"].lower()==u.removeprefix("https://doi.org/").lower()
            record["registered_title"]=r["titles"][0]["title"]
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
                nav=z.read("navigation.html").lower()
                assert all(x in nav for x in (b"search",b"import",b"placebo",b"held",b"import displaces the next open"))
            local=HERE.parent/"demo"/"first-read-memory.zip"
            assert package==local.read_bytes(), "public package differs from the checked demonstration"
            record["verified_package_sha256"]=sha256(package).hexdigest()
        data[u]=record
    return data

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true");cli.add_argument("--links",action="store_true")
    args=cli.parse_args();facts=audit();put(HERE/"verification.json",facts,args.verify)
    if args.links:put(HERE/"links.json",web_records(facts["external_uris"]),args.verify)
    print(facts["pages"],"pages;",facts["fonts_embedded"],"embedded font objects;",len(facts["external_uris"]),"external links; numeric checks passed.")
