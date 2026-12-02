"""Verify every manuscript table, the two real counterexamples, artifact identity and four PDF pages."""
import argparse
import hashlib
import itertools
import json
import re
from fractions import Fraction
from pathlib import Path
import pymupdf
from PIL import Image,ImageChops

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
FILES=("pinned/results.json","pinned/audit.json","boundary/example.json","boundary/results.json","necessary/results.json","order/results.json",
       "live/results.json","projected/packed-results.json","projected/logical.json","dispatch/timing.json","dispatch/verified.json","scale/results.json","demo/browser.json","demo/enumeration.json","demo/pinned-reachability.html","demo/preview.png",
       "../graph_memory_round69/codec/results.json")
def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def read(name):
    return json.loads((ROUND/name).read_bytes())


def numerics(tex):
    def row(cells):
        assert " & ".join(map(str,cells))+r"\\" in tex,cells
    pin=read("pinned/results.json")["before_read"]
    for k,label in [("free","None"),("read","Confirmed by earlier read"),("recent","Most recent"),("shuffled","Hash order"),("fixed","All")]:
        records=pin["mixed/"+k]
        assert records["queries"]==47 and records["full_order_hit3"]==17
        row([label,records["links"],records["files"],records["reachable_hit"]])
    assert pin["mixed/read"]["matched_rank_hit"]==22 and pin["all/read"]["queries"]==528
    c=read("boundary/results.json")
    free,last=[c["real"]["swe"][k] for k in ("free","last")]
    for field,label in [("possible_at_latest","In prefix on final witness"),("impossible_by_score","Three or more strictly ahead"),
                        ("tie_at_boundary","Boundary tie"),("reached","Reachable after all witnesses"),("rescued_by_earlier_witness","Recovered at earlier mention")]:
        row([label,format(free.get(field,0),","),format(last.get(field,0),",")])
    assert last["addresses"]==2619 and last["windows"]==283
    e=read("boundary/example.json")
    assert [e["counts"][k] for k in ("single_admissible_latest","earlier_rank_calls","rescued")]==[1256,11,1]
    assert last["impossible_by_score"]+last["possible_at_latest"]==1352
    for H,ms in [(32,[1473,603,963,500]),(128,[3306,1935,3311,1050])]:
        v=c["bench"][f"uniform-{H}/4"]["median_us"]
        assert [round(v[k]) for k in ("canonical","full_incremental","margins","latest_bound")]==ms
        assert ", ".join(format(x,",") for x in ms[:3])+" and "+format(ms[3],",") in tex
    v=read("necessary/results.json")
    assert [v["search"]["swe"][k] for k in ("possible","guaranteed","nonempty_guarantee","conditional_full")]==[920,457,257,228]
    assert [v["reads"]["mixed"][k] for k in ("sure_hit","conditional_hit","impossible_or_unseen_hit","false_guarantee_simple")]==[9,12,26,1]
    order_totals=read("order/results.json")["totals"]
    mixed=order_totals["mixed"]
    assert [mixed[k] for k in ("dynamic_guaranteed","frozen_guaranteed","guaranteed_frozen_only","windows_guaranteed",
                               "masks","orders_changed","dynamic_possible","frozen_possible")]==[66,70,4,3,426,35,205,196]
    assert [order_totals["swe-agent"].get(k,0) for k in ("windows","masks","orders_changed")]==[95,139,0]
    assert "Theorem~4.6" in tex and "mask-dependent" in tex and "independent random voters" in tex
    example=e["example"]
    events={t:(d,ids) for t,d,ids in example["window"]}
    def order(mask):
        votes={}
        last={}
        for t in mask:
            d,ids=events[t]
            for i,f in enumerate(ids):
                votes[f]=votes.get(f,0)+Fraction(1,d)
                last[f]=(t,-i)
        return sorted(votes,key=lambda f:(votes[f],last[f]),reverse=True)
    for name in ("final","witness"):
        q=example[name];rank=order(q["kept"])
        assert rank[:3]==q["top3"] and rank.index(1)+1==q["rank"]
    def ranges(pins):
        ranks=[]
        for n in range(5):
            for m in itertools.combinations(events,n):
                if set(pins)<=set(m):
                    q=order(m)
                    ranks.append(q.index(1)+1 if 1 in q else None)
        present=[r for r in ranks if r is not None]
        return min(present),max(present),None in ranks
    assert ranges([73])==(2,15,True)
    assert ranges([52,61])==(3,8,False)
    wal=read("live/results.json")["swe/8"]
    assert wal["events"]==283 and wal["full_per_run"]==wal["point_per_run"]==1132
    for k,label in [("raw","Source rows"),("tagged","Selective tags"),("answers_raw","Answers + source")]:
        r=wal["plans"][k]
        assert len(r["elapsed_ms"])==3
        row([label,r["volume"]["main_bytes"]//1024,format(r["full_us"]["p95"],".1f"),format(r["median_elapsed_ms"],".1f")])
    tagged=wal["plans"]["tagged"]["volume"]
    assert (tagged["marked"],tagged["source_bytes"],tagged["payload_bytes"]-tagged["source_bytes"])==(3,1568,17)
    warm=read("../graph_memory_round69/codec/results.json")["swe"]
    assert [warm[k]["all"]["p95_us"] for k in ("raw","tagged","answers_raw")]==[27.7,7.7,4.7]
    assert "attainable positions within the top three, and possible absence" in tex
    compact=read("projected/packed-results.json")
    logical=read("projected/logical.json")
    for panel,expect in (("swe",(625.25,282.9,21.5,26.0,32768,17,95241)),
                          ("swe-agent",(40.425,30.8,11.9,13.2,16384,7,651))):
        x=compact[panel]
        a=x["warm"]["classify"]
        t=x["warm"]["top"]
        b=x["build"]
        assert (a["raw"]["p95_us"],a["tagged"]["p95_us"])==expect[:2]
        assert (round(t["raw"]["p95_us"],1),t["tagged"]["p95_us"])==expect[2:4]
        assert b["raw"]["bytes"]==b["tagged"]["bytes"]==expect[4]
        assert b["tagged"]["blob_bytes"]-b["raw"]["blob_bytes"]==expect[5]
        assert logical[panel]["counts"]["mask_pairs"]==expect[6]
        assert "/".join(format(v,".1f") for v in expect[:2]) in tex
        assert "/".join(format(v,".1f") for v in expect[2:4]) in tex
    dispatch=read("dispatch/timing.json")
    endpoints=read("dispatch/verified.json")
    assert "best and worst ranks conditional on presence, clipped at four, plus possible absence" in tex
    for panel,mode,printed,total in (("swe","canonical","196.9/100.7",150626),
                                      ("swe-agent","canonical","50.5/33.3",3242),
                                      ("swe-agent","exhaustive","41.9/31.6",3242)):
        modes=dispatch["panels"][panel]["queries"]
        values=[modes[p+"_"+mode] for p in ("raw","tagged")]
        assert all(v["count"]==1536 for v in values)
        assert "/".join(format(v["p95_us"],".1f") for v in values)==printed and printed in tex
        assert endpoints[panel]["source_counts"]["file_endpoints"]==total
    large=read("scale/results.json")["repeated-swe"]
    systems=[large[k] for k in ("raw","tagged","answers_raw")]
    for sys in systems: assert sys["events"]==100000 and sys["sessions"]==49125
    assert [sys["sqlite_bytes"] for sys in systems]==[2732032,2736128,4481024]
    assert [sys["cache_128"]["all"]["p95_us"] for sys in systems]==[19.9,9.6,10.4]
    assert [sys["cache_4096"]["all"]["p95_us"] for sys in systems]==[17.3,5.9,4.6]
    for n in (100000,49125,2732032,2736128,4481024): assert format(n,",") in tex
    audits=read("pinned/audit.json")
    assert [audits[k]["masks"] for k in ("ties","varying_weights")]==[21206,19298]
    runs=read("demo/enumeration.json")
    names=("windows","pinSets","legalReplays","conditionalPairs","statusChecks")
    totals={k:sum(p[k] for p in runs.values()) for k in names}
    assert list(totals.values())==[817,9300,148767,306762,1526390]
    for v in totals.values(): assert format(v,",") in tex
    browser=read("demo/browser.json")
    assert (browser["html_sha256"],browser["network_requests"],browser["javascript_errors"])==(sha((ROUND/"demo/pinned-reachability.html").read_bytes()),0,0)
    return dict(possible=920,guaranteed=457,browser_audit=totals,raw_pinned_ranks=[2,7],other_pins_extrema=[3,8],wal_reads=2264)


def check(render):
    tex=(HERE/"paper.tex").read_text(encoding="utf-8")
    num=numerics(tex)
    assert not any(line.rstrip()!=line for line in tex.splitlines())
    with Image.open(ROUND/"demo/preview.png") as original, Image.open(HERE/"witness.png") as figure:
        crop=original.crop((100,397,680,720)).convert("RGB")
        assert ImageChops.difference(figure,crop).getbbox() is None
    pdf=pymupdf.open(HERE/"paper.pdf")
    assert len(pdf)==4 and pdf.metadata["author"]=="Working draft, authorship pending"
    verify_links=set(re.findall(r"\\href\{(https://[^}]+)",tex))
    assert any(re.match(r"https://github.com/daviondk/graph-memory-for-coding-agents/blob/[0-9a-f]{40}/",url) for url in verify_links)
    links=set()
    pages=[]
    preview=HERE/".preview"
    if render: preview.mkdir(exist_ok=True)
    for i,pg in enumerate(pdf,1):
        words=pg.get_text("words")
        assert list(pg.rect)==[0,0,612,792] and len(words)>400
        assert all(w[0]>42 and w[2]<570 and w[1]>30 and w[3]<735 for w in words)
        assert "\ufffd" not in pg.get_text()
        assert len(pg.get_images())==int(i==2)
        links.update(a["uri"] for a in pg.get_links() if a.get("uri"))
        bitmap=pg.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False)
        if render: bitmap.save(preview/f"page-{i}.png")
        pages.append(dict(words=len(words),raster_sha256=sha(bitmap.samples)))
    assert links==verify_links
    return dict(input_sha256={f:sha((ROUND/f).read_bytes()) for f in FILES},paper_sha256=sha((HERE/"paper.pdf").read_bytes()),
                tex_sha256=sha(tex.encode()),verified=num,pages=pages,dimensions_pt=[612,792],links=sorted(links))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--render",action="store_true")
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--links",action="store_true")
    opt=cli.parse_args()
    out=check(opt.render)
    dest=HERE/"verification.json"
    if opt.verify: assert json.loads(dest.read_bytes())==out
    else: dest.write_text(json.dumps(out,indent=2,sort_keys=True)+"\n",encoding="utf8")
    if opt.links:
        import requests
        for url in out["links"]:
            if "/graph-memory-for-coding-agents/blob/" in url:
                raw=url.replace("https://github.com/","https://raw.githubusercontent.com/").replace("/blob/","/")
                res=requests.get(raw,timeout=20)
                res.raise_for_status()
                assert res.content==(ROUND/"demo/pinned-reachability.html").read_bytes()
            else:
                with requests.get(url,timeout=20,stream=True) as resp: resp.raise_for_status()
    print(out["paper_sha256"],[p["words"] for p in out["pages"]])
