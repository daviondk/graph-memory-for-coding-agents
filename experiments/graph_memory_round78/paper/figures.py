"""Capture the live conflict view or plot the paired stream measurements."""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def capture(url):
    from PIL import Image
    from playwright.sync_api import sync_playwright
    from io import BytesIO

    candidates = ("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                  "C:/Program Files/Google/Chrome/Application/chrome.exe")
    binary = next((p for p in candidates if Path(p).exists()), None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=binary)
        try:
            page = browser.new_page(viewport={"width": 1060, "height": 780}, device_scale_factor=1.5)
            page.goto(url)
            page.locator("#demo").click()
            page.wait_for_function("document.querySelector('#status').textContent === 'Incompatible protections'")
            assert "G1" in page.locator("#diagnosis").inner_text()
            assert "18 file mentions" in page.locator("#result").inner_text()
            assert page.locator(".target").inner_text().split()[1] == "F5"
            # Capture only the controls and SQL outcome, at the same moment.
            raw = page.locator(".grid").screenshot()
            with Image.open(BytesIO(raw)) as im:
                im.convert("RGB").save(HERE / "conflict.png", optimize=True)
        finally:
            browser.close()


def plot():
    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.colors import HexColor
    from reportlab.pdfgen import canvas

    data = json.loads((HERE.parent/"incremental/ablation/summary.json").read_bytes())["families"]
    w, h = 246, 122
    font = Path(reportlab.__file__).parent/"fonts/Vera.ttf"
    pdfmetrics.registerFont(TTFont("PlotSans", str(font)))
    cv = canvas.Canvas(str(HERE/"stream.pdf"), pagesize=(w,h), invariant=1, pageCompression=1, initialFontName="PlotSans")
    cv.setTitle("Paired time saved by maintaining the prefix index")
    x0, x1 = 64, 238
    def x(v):
        return x0 + (v+2) * (x1-x0)/11
    blue, red, ink, light = [HexColor(v) for v in ("#21566F","#9D432A","#17252A","#9EA5A6")]
    cv.setFont("PlotSans",8)
    cv.setStrokeColor(light)
    cv.setLineWidth(.55)
    cv.line(x(0),25,x(0),98)
    cv.line(x0,25,x1,25)
    for tick in (-2,0,2,4,6,8):
        cv.line(x(tick),25,x(tick),22)
        cv.drawCentredString(x(tick),13,str(tick))
    cv.drawCentredString((x0+x1)/2,2,"Mean time saved per query (microseconds)")
    def marker(px, py, filled_square, color):
        cv.setFillColor(color)
        cv.setStrokeColor(color)
        if filled_square:
            cv.rect(px-1.6,py-1.6,3.2,3.2,fill=1,stroke=0)
        else:
            cv.circle(px,py,1.9,fill=1,stroke=0)
    for k,color,title,loc in ((False,blue,"Every update",66),(True,red,"Final update only",147)):
        marker(loc,112,k,color)
        cv.setFillColor(ink)
        cv.drawString(loc+5,109.5,title)
    for family,label,py in (("Claude","Claude Code",86),("moatless","Moatless",63),("codestory","CodeStory",40)):
        cv.setFillColor(ink)
        cv.drawRightString(57,py-2,label)
        for mode,shift,square,color in (("each",3,False,blue),("last",-3,True,red)):
            z=data[family][mode]["I_minus"]["B"]
            mean=-z["mean_delta"]
            lo,hi=[-x for x in reversed(z["mean_delta_ci"])]
            assert lo<=mean<=hi
            y=py+shift
            cv.setStrokeColor(color)
            cv.setLineWidth(1)
            cv.line(x(lo),y,x(hi),y)
            for end in (lo,hi):
                cv.line(x(end),y-1.8,x(end),y+1.8)
            marker(x(mean),y,square,color)
    cv.showPage()
    cv.save()


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--capture",metavar="URL")
    cli.add_argument("--plot",action="store_true")
    args=cli.parse_args()
    if args.capture:
        capture(args.capture)
    if args.plot:
        plot()
