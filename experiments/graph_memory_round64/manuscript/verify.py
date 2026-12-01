"""Verify the typeset demo against its SQLite operations, raw R63/R64 outcomes, and evidence links."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import sys
import time
import unicodedata
from urllib.request import Request, urlopen
import fitz

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
OLD=ROUND.parent/"graph_memory_round63"
sys.path.insert(0,str(ROUND/"demo"))
import serve


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def save(path,data):
    path.write_text(json.dumps(data,sort_keys=True,indent=2)+"\n","utf8",newline="\n")


def serving_check(tex):
    results=read(ROUND/"serving"/"results.json")
    calls=read(ROUND/"serving"/"calls.json.gz")
    assert results["sqlite"]==calls["sqlite"] and calls["warm_statements"]
    assert results["sqlite"] in tex
    arms=("json-lazy","temp-lazy","bind-lazy")
    checked={}
    for tag in ("base06","base4"):
        pool=results["pools"][tag]
        queries=calls["pools"][tag]
        inputs=read(ROUND/"dispatch"/(tag+"-inputs.json.gz"))
        assert queries.keys()==inputs.keys() and len(queries)==pool["n"]==345
        sums=Counter()
        for q,call in queries.items():
            row=inputs[q]
            weights=Counter(row["paths"][i] for slots in row["events"] for _,_,indices in slots for i in indices)
            packed=json.dumps(sorted(weights.items()),ensure_ascii=False,separators=(",",":")).encode()
            assert sha256(packed).hexdigest()==call["out_hash"]
            assert len(weights)==call["positive"] and sum(weights.values())==call["weight"]
            for arm in arms:
                sums[arm]+=call["arms"][arm]["total"]["steps"]
        counts=[sums[arm] for arm in arms]
        assert counts==[pool["groups"]["all"][a]["total"]["steps"] for a in arms]
        gains=[f"{100*(1-counts[0]/v):.2f}" for v in counts[1:]]
        assert all(f"{v:,}" in tex for v in counts) and all(v+r"\%" in tex for v in gains)
        checked[tag]=dict(queries=len(queries),steps=dict(sums),percentage_savings=gains)
    return checked


def panel_timing():
    folder=ROUND/"serving"/"timing"
    matched=folder/"transaction"
    results=read(matched/"results.json")
    raw=read(matched/"measurements.json.gz")
    digest=sha256((matched/"measurements.json.gz").read_bytes()).hexdigest()
    control=read(matched/"transactions.json")
    assert digest==results["raw_sha256"]==control["measurements_sha256"]
    assert raw["blocks"]==results["blocks_per_group"]==12 and raw["inner_repeats"]==16
    states=control["default_state_probed"]
    assert {a for a,s in states.items() if s["after_warmed_request"]}=={"temp"}
    assert control["common_begin"]["verified_groups"]==len(raw["groups"])
    default=read(folder/"results.json")
    output={}
    for tag in ("base06","base4"):
        groups=[g for g in raw["groups"] if g["pool"]==tag]
        assert sum(len(g["queries"]) for g in groups)==345
        times={}
        for arm in ("bind","json","temp"):
            totals=[sum(g["blocks"][i]["ns"][arm] for g in groups)/16e6 for i in range(12)]
            actual=median(totals)
            assert actual==results["pools"][tag]["all"]["panel_ms"][arm]["median"]
            times[arm]=actual
        original=default["pools"][tag]["all"]["panel_ms"]
        assert original["temp"]["median"]<original["bind"]["median"]<original["json"]["median"]
        assert times["bind"]<times["json"]<times["temp"]
        output[tag]={a:f"{x:.2f}" for a,x in times.items()}
    return output


def validate():
    tex=(HERE/"paper.tex").read_text("utf8")
    stripped=re.sub(r"\\textbf\{([^}]+)\}",r"\1",tex)
    result=read(OLD/"codenib"/"results.json.gz")["summaries"]["overall"]
    guarded=read(ROUND/"depth"/"results.json.gz")["codenib"]["overall"]
    metrics=("Recall@5","Recall@10","BCY@8000","MRR")
    table=[]
    for arm in ("native","path","history","path_history","path_reassigned","guard"):
        x=(guarded if arm=="guard" else result)["metrics"][arm]
        values=[f"{100*x[k]:.2f}" if k!="MRR" else f"{x[k]:.4f}".lstrip("0") for k in metrics]
        assert "&"+"&".join(values)+r"\\" in stripped,(arm,values)
        table.append(values)
    q=serve.DEFAULT
    with closing(serve.connect()) as db:
        rows={}
        for m in ("native","path","history","path_history","guard"):
            row=serve.inspect(db,q,m,set(),True)
            idx=row["evaluation"]["gold"][0];rows[m]=row["order"].index(idx)+1
        revoked=serve.inspect(db,q,"path_history",{"d8c56b0253640b9f180ee09093c38892d31661d7"},True)
        rows["withdraw"]=revoked["order"].index(idx)+1
    assert [rows[k] for k in ("native","path","history","path_history","withdraw")]==[16,9,3,1,9]
    snap=serve.age.evaluate("w3lib",0); end=serve.age.evaluate("w3lib",8)
    sqlite=[snap["source"]["join_blob"],snap["source"]["mask_blob"],snap["positive"]["join_blob"],snap["positive"]["mask_blob"],end["positive"]["join_blob"],end["positive"]["mask_blob"]]
    assert sqlite==[53,24,24,24,0,0]
    totals=read(OLD/"signatures"/"results.json")["totals"]
    physical=[[totals[k]["context"]["queries"],totals[k]["source"]["blob_bytes"],totals[k]["positive"]["blob_bytes"],totals[k]["write"]["index_blob_written"]] for k in ("split_join","signatures")]
    assert physical==[[238,6505,4800,10401],[238,4800,4800,39350]]
    for row in physical:
        assert all(f"{v:,}" in tex for v in row)
    serving=serving_check(tex)
    elapsed=panel_timing()
    pilot=read(ROUND/"solver"/"results.json")["overall"]["arms"]
    passes=[[v["n"],v["ok"],v["passed_examples"],v["oracle_examples"]] for v in pilot.values()]
    assert passes==[[15,13,70,74],[15,13,70,74]]
    effects={}
    for name in ("path_history-path","path_history-native","path_history-path_reassigned"):
        vec=result["comparisons"][name]["paired_cluster_intervals"]["Recall@5"]
        interval=[f"{100*d:.2f}" for d in vec]
        for x in interval: assert x.lstrip("-") in tex
        effects[name]=interval
    paper=HERE/"paper.pdf"
    doc=fitz.open(paper)
    assert len(doc)==4 and all(tuple(p.rect)==(0,0,612,792) for p in doc)
    all_fonts=sorted({font[0] for pg in doc for font in pg.get_fonts()})
    assert all(doc.extract_font(ref)[-1] for ref in all_fonts)
    pdf_links={x["uri"] for pg in doc for x in pg.get_links() if x.get("uri")}
    tex_links=set(re.findall(r"\\href\{(https://[^}]+)",tex))
    assert pdf_links==tex_links and len(tex_links)==11
    words=[pg.get_text("words") for pg in doc]
    assert min(map(len,words))>400
    assert all(pg.rect.contains(fitz.Rect(*w[:4])) for pg,listing in zip(doc,words) for w in listing)
    pdf_text=unicodedata.normalize("NFKC"," ".join(pg.get_text() for pg in doc))
    for term in ("Working draft","affiliations pending","OpenAI Codex","d8c56b0","54.07","51.49","6,505","70 of 74"):
        assert term in pdf_text
    for pool in serving.values():
        assert all(f"{n:,}" in pdf_text for n in pool["steps"].values())
        assert all(value+"%" in pdf_text for value in pool["percentage_savings"])
    for pool in elapsed.values():
        assert all(value in pdf_text and value in tex for value in pool.values())
    return dict(pages=len(doc),fonts_embedded=len(all_fonts),external_links=sorted(pdf_links),page_words=list(map(len,words)),
                paper_sha256=sha256(paper.read_bytes()).hexdigest(),table=table,project_cluster_intervals=effects,
                observed_query=q,position_by_method=rows,sqlite_layout_bytes=sqlite,physical_panel_counts=physical,
                sqlite_path_serving=serving,matched_panel_median_ms=elapsed,downstream=passes)


def check_external(links):
    data={}
    for url in links:
        endpoint=url
        if url.startswith("https://doi.org/"):
            endpoint="https://api.crossref.org/works/"+url.removeprefix("https://doi.org/")
        if url.startswith("https://huggingface.co/"):
            endpoint="https://huggingface.co/api/datasets/sysevol-ai/codenib-arb-rankings/revision/9ac10c350738533b5444cf4e68ac9a3b83531d24"
        if url.startswith("https://github.com/"):
            endpoint="https://api.github.com/repos/daviondk/graph-memory-for-coding-agents/contents/experiments/graph_memory_round64/demo?ref=research/graph-memory-round20"
        for attempt in range(3):
            try:
                request=Request(endpoint,headers={"User-Agent":"Research-Artifact-Verification/1"})
                with urlopen(request,timeout=18) as res:
                    body=res.read()
                    row={"status":res.status,"verification_endpoint":endpoint}
                break
            except OSError:
                if attempt==2:
                    raise
                time.sleep(2**attempt)
        if "api.crossref.org" in endpoint:
            row["registered_title"]=json.loads(body)["message"]["title"][0]
        if "api.github.com/" in endpoint:
            assert {"README.md","graph-memory-demo.zip"} <= {x["name"] for x in json.loads(body)}
        if "huggingface.co/api" in endpoint:
            assert json.loads(body)["sha"]=="9ac10c350738533b5444cf4e68ac9a3b83531d24"
        data[url]=row
    return data


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--links",action="store_true",help="Check external records and the published artifact against their authorities")
    args=cli.parse_args()
    res=validate()
    if args.verify:
        assert res==read(HERE/"verification.json")
    else:
        save(HERE/"verification.json",res)
    if args.links:
        out=check_external(res["external_links"])
        if args.verify:
            assert out==read(HERE/"links.json")
        else:
            save(HERE/"links.json",out)
    print(f'{res["pages"]} pages, {res["fonts_embedded"]} embedded fonts, {len(res["external_links"])} external URLs, table and two interactive replays verified.')
