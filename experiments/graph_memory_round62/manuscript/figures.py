"""Capture the measured viewer control and plot project-level confirmation results."""
from pathlib import Path
import json
import reportlab
from playwright.sync_api import sync_playwright
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
for name, font in (("Graph", "Vera.ttf"), ("GraphB", "VeraBd.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(Path(reportlab.__file__).parent / "fonts" / font)))

def plot_projects():
    chart = Canvas(str(HERE / "projects.pdf"), pagesize=(247, 145), invariant=True, initialFontName="Graph")
    rows = []
    for group, name in (("new", "new-results"), ("confirmation", "confirm-results")):
        data = json.loads((BASE / "point_refill" / (name + ".json")).read_bytes())
        base = group + "/1024/12/"
        frontier, point = [data[base + a]["projects"] for a in ("frontier", "threats")]
        for project in sorted(frontier, key=str.casefold):
            rows.append((project.split("/")[-1], frontier[project]["wire"]-point[project]["wire"]))
    chart.setFillColor(HexColor("#233747"))
    chart.setFont("GraphB", 7.5)
    chart.drawString(2, 136, "Application bytes saved over full refill, by project")
    for j, (project, amount) in enumerate(rows):
        y = 124 - 10*j
        if j >= 6:
            y -= 3
        chart.setFont("Graph", 7)
        chart.setFillColor(HexColor("#233747"))
        chart.drawString(2, y, project)
        chart.setFillColor(HexColor("#347466" if j < 6 else "#68659a"))
        chart.rect(87, y+.4, amount*.28, 4.7, fill=1, stroke=0)
        chart.setFillColor(HexColor("#233747"))
        chart.drawString(89+amount*.28, y, str(amount))
    chart.setStrokeColor(HexColor("#cdd9d7"))
    chart.line(1, 69, 244, 69)
    chart.showPage()
    chart.save()


def architecture():
    chart = Canvas(str(HERE / "architecture.pdf"), pagesize=(247, 126), invariant=True, initialFontName="Graph")
    def box(x, y, w, h, fill, title, first, second):
        chart.setStrokeColor(HexColor("#8b9b9d"))
        chart.setFillColor(HexColor(fill))
        chart.roundRect(x, y, w, h, 3, fill=1, stroke=1)
        chart.setFillColor(HexColor("#193640"))
        chart.setFont("GraphB", 7.6)
        chart.drawString(x+5,y+h-11,title)
        chart.setFont("Graph", 6.8)
        chart.drawString(x+5,y+h-21,first)
        chart.drawString(x+5,y+h-29,second)
    def arrow(x, y, x1, y1):
        import math
        chart.setStrokeColor(HexColor("#38635d"))
        chart.setLineWidth(.9)
        chart.line(x,y,x1,y1)
        theta=math.atan2(y1-y,x1-x)
        for t in (theta-.48,theta+.48):
            chart.line(x1,y1,x1-4*math.cos(t),y1-4*math.sin(t))
    box(1,89,245,35,"#edf3ee","Confirmed Git prefix","A shared append stream advances scores at both endpoints.","Priorities and the final ranked answer stay with the reader.")
    box(1,36,111,37,"#f1f0f7","Reader / cache","Exact scores, touched IDs,","bounds and optional ID mark")
    box(135,36,111,37,"#e8f2ef","SQLite / source","Event postings or indexed","pair counts at the same prefix")
    arrow(52,88,52,75)
    arrow(186,88,186,75)
    arrow(114,61,133,61)
    arrow(133,48,114,48)
    chart.setFont("GraphB",7.5)
    chart.setFillColor(HexColor("#193640"))
    chart.drawString(2,23,"Return visit")
    chart.setFont("Graph",7.2)
    chart.drawString(2,13,"Empty candidate set: return the certified scored list locally.")
    chart.drawString(2,3,"Uncertain candidates: request exact scores, then promote them.")
    chart.showPage()
    chart.save()


def capture_viewer():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 630, "height": 1220}, device_scale_factor=1.5)
        page.goto((BASE / "demo" / "index.html").as_uri())
        page.wait_for_function("document.querySelector('#wire').textContent.includes('14')")
        a, b = [page.locator(s).bounding_box() for s in (".controls", ".metrics")]
        box = {"x": a["x"]-3, "y": a["y"]-3, "width": a["width"]+6, "height": b["y"]+b["height"]-a["y"]+5}
        page.screenshot(path=str(HERE/"viewer.png"), clip=box)
        browser.close()

if __name__ == "__main__":
    plot_projects()
    architecture()
    capture_viewer()
