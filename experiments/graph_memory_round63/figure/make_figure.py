"""Render the existing paired count-vs-native result. Requires ReportLab and Poppler pdftoppm."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import mean
import subprocess

from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "dense_transfer"
OUTPUT = HERE / "cochange-qwen8-project-effects"
WIDTH, HEIGHT = 682, 425
INK = "#172A35"
MUTED = "#485C66"
GRID = "#D2DDE0"
LIGHT = "#E7EDED"
POS = "#006C66"
NEG = "#A84C24"


def read(name):
    return json.loads(gzip.decompress((DATA / name).read_bytes()))


def measures():
    inputs = read("inputs.json.gz")
    graded = read("graded.json.gz")
    results = read("results.json.gz")
    assert set(inputs) == set(graded)
    observations = defaultdict(list)
    for q, r in inputs.items():
        observations[r["repo"]].append(graded[q]["count"]["Recall@5"] - graded[q]["native"]["Recall@5"])
    rows = sorted([(repo, len(values), 100*mean(values)) for repo,values in observations.items()],
                  key=lambda r:(-r[2],-r[1],r[0]))
    for repo,n,delta in rows:
        record = results["repo:"+repo]["comparisons"]["count-native"]
        assert record["n"] == n and abs(delta-100*record["delta"])<1e-10
    total = sum(n for repo,n,d in rows)
    primary = results["overall"]["comparisons"]["count-native"]
    assert abs(sum(n*d for repo,n,d in rows)/total-100*primary["delta"])<1e-10
    assert abs(mean(d for repo,n,d in rows)-100*primary["project_macro"])<1e-10
    return rows, primary


def signed(v):
    return f"{v:+.2f}"


def draw():
    rows, summary = measures()
    nonzero = [r for r in rows if r[2]]
    zero = [r for r in rows if not r[2]]
    assert len(nonzero)==8 and len(zero)==17
    c = Canvas(str(OUTPUT.with_suffix(".pdf")), pagesize=(WIDTH,HEIGHT), invariant=1, pageCompression=1)
    c.setTitle("Historical co-change and dense file retrieval")
    c.setSubject("Agent Retrieval Bench, native Qwen3-Embedding-8B and a historical co-change counter")
    def text(x, y, value, size=9, bold=False, color=INK, align="left"):
        c.setFont("Helvetica-Bold" if bold else "Helvetica",size)
        c.setFillColor(HexColor(color))
        {"left":c.drawString,"right":c.drawRightString,"center":c.drawCentredString}[align](x,HEIGHT-y,value)
    def line(x1,y1,x2,y2,color=GRID,wide=0.6):
        c.setStrokeColor(HexColor(color))
        c.setLineWidth(wide)
        c.line(x1,HEIGHT-y1,x2,HEIGHT-y2)
    def point(x,y,positive):
        c.setFillColor(HexColor(POS if positive else NEG))
        if positive:
            c.circle(x,HEIGHT-y,3.35,fill=1,stroke=0)
        else:
            c.rect(x-3.1,HEIGHT-y-3.1,6.2,6.2,fill=1,stroke=0)
    text(22,28,"Historical co-change and dense file retrieval",22,True)
    text(22,47,"Paired change in Recall@5 after reranking Qwen3-Embedding-8B with co-change counts.",11)
    text(22,62,"Agent Retrieval Bench   |   287 queries   |   25 repositories   |   original top-20 candidate sets",9.6,color=MUTED)
    line(22,74,660,74)
    text(22,96,f"Nonzero change ({len(nonzero)} repositories)",13,True)
    text(461,96,f"Zero change ({len(zero)} repositories)",13,True)
    text(22,116,"Repository",9,True,color=MUTED)
    text(170,116,"Queries",9,True,color=MUTED,align="right")
    text(276,116,"Change in Recall@5 (pp)",9,True,color=MUTED,align="center")
    text(429,116,"pp",9,True,color=MUTED,align="right")
    text(461,116,"Repository",9,True,color=MUTED)
    text(660,116,"Queries",9,True,color=MUTED,align="right")
    line(448,85,448,324,LIGHT)
    lo,hi,left,right = -36,20,183,371
    def coord(delta):
        return left+(delta-lo)*(right-left)/(hi-lo)
    for v in (-30,-20,-10,0,10,20):
        x=coord(v)
        line(x,125,x,268,MUTED if v==0 else LIGHT,0.8 if v==0 else 0.45)
        text(x,281,str(v),8.5,color=MUTED,align="center")
    for j,(repo,n,d) in enumerate(nonzero):
        y=131+j*19
        text(22,y+3,repo,9.5)
        text(170,y+3,str(n),9.5,align="right")
        line(coord(0),y,coord(d),y,POS if d>0 else NEG,1.35)
        point(coord(d),y,d>0)
        text(429,y+3,signed(d),9.5,True,POS if d>0 else NEG,"right")
    for j,(repo,n,d) in enumerate(zero):
        y=131+j*11.65
        text(461,y,repo,9.25)
        text(660,y,str(n),9.25,align="right")
    text(22,311,f'{summary["wins"]} queries gained recall, {summary["losses"]} lost recall and {summary["ties"]} were unchanged.',9.5,color=MUTED)
    line(22,329,660,329)
    text(22,350,"Averaging across repositories",12.5,True)
    text(22,372,"Equal weight per query",10,True)
    text(166,372,signed(100*summary["delta"])+" pp",11,True,POS)
    low,high=summary["cluster_interval"]
    text(236,372,f"95% interval [{signed(100*low)}, {signed(100*high)}]",9.5,color=MUTED)
    text(436,372,"Equal weight per repository",10,True)
    text(660,372,signed(100*summary["project_macro"])+" pp",11,True,NEG,"right")
    text(22,396,"The 95% bootstrap interval resamples whole repositories (10,000 draws) and weights their queries equally.",9,color=MUTED)
    text(22,410,"pp = percentage points. Historical counts use up to eight past co-change events per supplied anchor path.",9,color=MUTED)
    c.showPage()
    c.save()
    subprocess.run(["pdftoppm","-r","180","-png","-singlefile",str(OUTPUT.with_suffix(".pdf")),str(OUTPUT)],check=True)


if __name__=="__main__":
    draw()
