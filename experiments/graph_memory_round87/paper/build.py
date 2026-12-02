"""Cross-check paper claims, rebuild cached IEEEtran PDF, and render each page."""
import argparse
from collections import Counter
import gzip
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import fitz
from PIL import Image

HERE = Path(__file__).resolve().parent
R87 = HERE.parent
sys.path.insert(0, str(R87 / "demo"))
import engine

CROP = (158, 183, 1241, 770)


def load(name):
    path = R87 / name
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if name.endswith(".gz") else body)


def interval(effect, expected):
    got = [round(x * 100, 2) for x in (effect["mean"], *effect["ci95"])]
    assert got == expected, (got, expected)


def claims():
    tex = (HERE / "paper.tex").read_text("utf-8")
    main = load("ranking/results.json")
    ranked = main["evaluations"]
    assert main["train"]["counts"] == {"searches": 3855, "targets": 2489, "visible": 2086}
    other = load("cross_agent/results.json")
    table = [("Target intervals", "targets"), ("Latest search", "Latest"), ("Newest searches first", "Search"),
             ("Age-weighted inverse position", "Position"), ("Ten per-file features", "Flat"),
             ("Plus search-overlap features", "Graph"), ("Pool ceiling", "Oracle")]
    for title, arm in table:
        cursor = [ranked[p]["counts"]["targets"] if arm == "targets" else ranked[p]["methods"][arm]["hit_micro"]
                  for p in ("July4", "July3")]
        claude = [other[p]["targets"] if arm == "targets" else other[p]["methods"][arm]["hit"]
                  for p in ("Claude4","Claude3")]
        assert title + "&" + "&".join(map(str, cursor + claude)) in tex, title
    test = ranked["July4"]
    assert test["sessions"] == 108 and test["projects"] == 64
    assert [round(test["methods"]["Flat"][k]*100, 2) for k in ("hit_task","mrr_task")] == [54.36, 34.98]
    interval(test["contrasts"]["Flat-Search"]["hit"], [4.98, 2.54, 7.69])
    assert test["counts"]["wins"] == test["counts"]["losses"] == 0
    controls = load("baselines/results.json")
    assert len(controls["training"]) == 11 and controls["selected"] == "Static"
    perf = controls["evaluations"]
    assert "Fixed history mixture&473&455&177&188" in tex
    assert [perf[p]["scores"]["Static"]["hits"] for p in ("July4", "July3")] == [473,455]
    assert [other[p]["methods"]["Static"]["hit"] for p in ("Claude4","Claude3")] == [177,188]
    interval(perf["July4"]["flat_minus"]["Static"]["hit"], [2.56,.45,4.84])
    interval(perf["July4"]["flat_minus"]["Static"]["mrr"], [3.13,1.57,4.78])
    interval(perf["July3"]["flat_minus"]["Static"]["hit"], [2.59,-.51,5.93])
    audited = load("ranking/audit.json")["July4"]
    assert (audited["wins_flat_vs_search"], audited["losses_flat_vs_search"]) == (81,26)
    fact = load("ranking/factorial/results.json")
    cell = fact["evaluations"]["July4"]
    assert [cell["arms"][x]["hit"] for x in ("S","SR")] == [483,494]
    assert [cell["counts"]["R_given_S_" + x] for x in ("wins","losses")] == [18,7]
    interval(cell["contrasts"]["R_given_S"]["hit"], [1.18,0.11,2.35])
    low, high = fact["evaluations"]["Spring4"]["contrasts"]["R_given_S"]["hit"]["ci95"]
    assert low < 0 < high
    streams = Counter()
    for panel in fact["streaming"].values():
        streams.update(panel["counts"])
    assert [streams[x] for x in ("searches", "candidate_rows_verified")] == [7590,161550]
    interval(other["Claude4"]["flat_minus"]["Search"]["hit"], [2.68,.41,5.19])
    interval(other["Claude3"]["flat_minus"]["Search"]["hit"], [.22,-1.32,1.67])
    interval(other["Claude4"]["flat_minus"]["Static"]["hit"], [.89,-1.99,3.91])
    assert all(r["sessions"] == 110 for r in other.values())
    cost = load("ranking/storage/results.json")["July4"]
    assert (cost["snapshots"], cost["totals"]["journal_bytes"], cost["totals"]["state_bytes"]) == (1373,189367,223020)
    for k, scale, expected in (("bytes",1,[20.77,18.04,23.75]), ("time",.001,[-1.71,-2.43,-.98])):
        effect = cost["deltas"][k]
        assert [round(x*scale,2) for x in (effect["mean"],*effect["ci95"])] == expected
    sessions = engine.corpus()["sessions"]
    assert (len(sessions),sum(bool(v["search"]) for v in sessions.values()))==(436,422)
    for sid, step, tick, flat, chronological in (("246a7e6cf1699e52362a",4,33,3,0),
                                                 ("2c6ec82159401365e031",1,37,0,3)):
        for mode, rank in (("Flat",flat),("Search",chronological)):
            v = engine.view(sid, step, mode)
            assert v["tick"] == tick and engine.actual(sessions[sid],step) == 15
            recs = v["recommendation"]
            place = next((i for i,rec in enumerate(recs,1) if rec["file"]==15),0)
            assert rank == place
            if tick==33:
                assert v["latest"]==[2] and v["files"]==17 and v["opens"]==6
            if tick==33 and place:
                row=recs[place-1]
                assert (row["search_rank"],row["occurrences"],row["confirmed"])==(12,1,2)
                assert math.isclose(sum(row["terms"].values()), row["score"])


def render(docpath, preview):
    pages = []
    with fitz.open(docpath) as doc:
        assert 1 <= len(doc) <= 4
        for p in doc:
            assert p.rect == fitz.Rect(0,0,612,792)
            assert p.get_fonts() and all(doc.extract_font(row[0])[-1] for row in p.get_fonts())
            pix = p.get_pixmap(matrix=fitz.Matrix(1.05,1.05),alpha=False)
            pages.append(Image.frombytes("RGB",(pix.width,pix.height),pix.samples))
        print("Pages:",len(doc),"; words:",[len(p.get_text("words")) for p in doc])
        raw = unicodedata.normalize("NFKC"," ".join(page.get_text() for page in doc))
        for needle in ("Agent Memory Replay","BrainBox","Fig. 2","Claude 4","Cursor 3","Fixed history mixture",
                       "session 015","161,550","2,086","54.36","34.98","1.18","2.68","0.22",
                       "189,367","223,020","20.77","1.71","2.56","3.13","2.59","OpenAI Codex"):
            assert needle in raw,needle
        assert "??" not in raw and "\ufffd" not in raw
        links = [link.get("uri","") for page in doc for link in page.get_links()]
        assert all(any(token in link for link in links) for token in ("1181777","2336670","2611.17440","23250505","round87/demo","agent-memory-replay.mp4"))
        assert any(row[2:4] == (CROP[2]-CROP[0],CROP[3]-CROP[1]) for p in doc for row in p.get_images())
    if preview:
        sheet = Image.new("RGB",(sum(p.width for p in pages),max(p.height for p in pages)),"white")
        for i,p in enumerate(pages):
            sheet.paste(p,(i*p.width,0))
        sheet.save(preview)


def effect_chart():
    cursor = load("baselines/results.json")["evaluations"]
    claude = load("cross_agent/results.json")
    rows = [(label, panel["flat_minus"]["Static"]["hit"]) for label, panel in
            (("Cursor 4",cursor["July4"]), ("Cursor 3",cursor["July3"]),
             ("Claude 4",claude["Claude4"]), ("Claude 3",claude["Claude3"]))]
    lines = [r"\setlength{\unitlength}{1pt}",r"\footnotesize\begin{picture}(232,97)"]
    def put(x, y, body):
        lines.append(r"\put(%.3f,%.3f){%s}" % (x,y,body))
    def coord(pct):
        return 95 + 18*pct
    put(coord(0),16,r"\line(0,1){74}")
    put(coord(-2.2),16,r"\line(1,0){155}")
    for mark in (-2,0,2,4,6):
        x=coord(mark)
        put(x,13,r"\line(0,1){3}")
        put(x,5,r"\makebox(0,0){$%d$}" % mark)
    for i,(name,metric) in enumerate(rows):
        y=82-17*i
        lo,hi = [coord(100*t) for t in metric["ci95"]]
        put(0,y,r"\makebox(0,0)[l]{%s}" % name)
        put(lo,y,r"\line(1,0){%.3f}" % (hi-lo))
        for x in (lo,hi):
            put(x,y-2.5,r"\line(0,1){5}")
        put(coord(100*metric["mean"])-1.9, y-1.9,r"\rule{3.8pt}{3.8pt}")
    return "\n".join(lines+[r"\end{picture}"])+"\n"


def build(preview):
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        work = Path(name)
        shutil.copyfile(HERE / "paper.tex", work / "paper.tex")
        (work / "effect.tex").write_text(effect_chart(),encoding="ascii")
        with Image.open(R87 / "demo/exhibit.png") as screen:
            assert screen.size == (1400,950)
            screen.crop(CROP).save(work / "view.png")
        subprocess.run(["tectonic","--only-cached","paper.tex"], cwd=work, check=True,
                       env=dict(os.environ,SOURCE_DATE_EPOCH="1"))
        render(work / "paper.pdf",preview)
        shutil.copyfile(work / "paper.pdf",HERE / "paper.pdf")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build",action="store_true")
    mode.add_argument("--verify",action="store_true")
    cli.add_argument("--preview",type=Path)
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    claims()
    if args.build:
        build(args.preview)
    else:
        render(HERE / "paper.pdf",args.preview)
