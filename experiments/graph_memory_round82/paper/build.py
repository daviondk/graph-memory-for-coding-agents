"""Build the ICDE demonstration draft and verify its numbers against the released artifacts."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
import fitz
from PIL import Image

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent


def check(ok,desc):
    if not ok:
        raise ValueError(desc)


def read(path):
    return json.loads((ROUND/path).read_bytes())


def verify(path):
    edges=read("retention/bound/results.json")
    check(sum(edges["ranked_queries"].values())==3586 and edges["exhaustive_skew"]["partitions"]==4140,
          "ranked examples and states")
    data=edges["sqlite"]
    check(data["total_sql_reads"]==9216 and data["queries_per_budget"]*9==18432 and
          data["results"][4]["weighted_probes"]==2560,"SQLite read counts")
    actual=read("retention/results.json")
    projection=read("retention/lookahead/results.json")
    for p,fee,opt,forecast in (("3",13402,12997,13521),("4",13444,12855,13512)):
        check(actual[p]["weights"]["4"]["Myopic"]["cost"]==fee and
              actual[p]["weights"]["4"]["Offline"]["cost"]==opt and
              projection[p]["aggregate"]["Projected"]["cost"]==forecast,"observed tariffs")
    for folder,expected in (("stream/tiny",{"3":435,"4":451}),("replication/tiny",{"1":1395,"2":1469})):
        panels=read(folder+"/results.json")
        for run,queries in expected.items():
            check(panels[run]["queries"]==queries,"published query counts")
            comparison=panels[run]["contrasts"]["TinyInt-HeapInt"]
            check(comparison["ci_us"][1]<0,"matched heap comparison")
    with fitz.open(path) as doc:
        check(1<len(doc)<=4,"IEEE demonstration page limit")
        for page in doc:
            check(tuple(page.rect)==(0,0,612,792),"US Letter")
            check(all(page.rect.contains(fitz.Rect(w[:4])) for w in page.get_text("words")),"content bounds")
            check(all(doc.extract_font(f[0])[3] for f in page.get_fonts()),"embedded fonts")
            check(len(page.get_text().split())>=90,"mostly blank page")
        normalized=unicodedata.normalize("NFKC"," ".join(" ".join(page.get_text() for page in doc).split()))
        for term in ("3,586","4,140","18,432","9,216","13,402","13,444","12,997","12,855",
                     "3,750","1,395","1,469","27.78%","OpenAI Codex","ACKNOWLEDGMENTS","REFERENCES"):
            check(term in normalized,term)
        check("??" not in normalized and "\ufffd" not in normalized,"unresolved glyphs/references")
        links=[ln.get("uri","") for page in doc for ln in page.get_links()]
        for part in ("graph_memory_round82","1509.06257","2505.20411","yike/topk","p478_karlschnaitter"):
            check(any(part in u for u in links),part)
        with Image.open(ROUND/"exhibit/decision.png") as screen:
            check(any(im[2:4]==screen.size for page in doc for im in page.get_images()),"exhibit capture")
    print("Verified IEEE draft, quantitative claims, links, fonts and captured decision screen.")


def build():
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        work=Path(name)
        from session_figure import figure
        figure(work/"session.pdf")
        with fitz.open(work/"session.pdf") as chart:
            chart[0].get_pixmap(matrix=fitz.Matrix(4,4)).save(work/"session.png")
        shutil.copyfile(HERE/"paper.tex",work/"paper.tex")
        shutil.copyfile(ROUND/"exhibit/decision.png",work/"decision.png")
        subprocess.run(["tectonic","--only-cached","paper.tex"],cwd=work,check=True,
                       env=dict(os.environ,SOURCE_DATE_EPOCH="1"))
        verify(work/"paper.pdf")
        shutil.copyfile(work/"paper.pdf",HERE/"paper.pdf")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build",action="store_true")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if args.build:
        build()
    else:
        verify(HERE/"paper.pdf")
