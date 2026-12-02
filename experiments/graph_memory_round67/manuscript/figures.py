"""Generate the evidence diagram and capture a live withdrawal through the offline UI."""
import argparse
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
from threading import Thread
import reportlab
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"graph_memory_round65"/"demo"))
import serve

def diagrams():
    for key,file in (("Paths","Vera.ttf"),("PathsB","VeraBd.ttf")):
        pdfmetrics.registerFont(TTFont(key,str(Path(reportlab.__file__).parent/"fonts"/file)))
    c=Canvas(str(HERE/"evidence.pdf"),pagesize=(250,150),initialFontName="Paths",invariant=True)
    def text(x,y,label,size=8,bold=False,color="#17363b"):
        c.setFillColor(HexColor(color));c.setFont("PathsB" if bold else "Paths",size);c.drawString(x,150-y,label)
    def box(x,y,w,h,title,sub):
        c.setFillColor(HexColor("#edf3ee"));c.setStrokeColor(HexColor("#b2c5bc"))
        c.roundRect(x,150-y-h,w,h,4,fill=True,stroke=True);text(x+6,y+12,title,8.5,True);text(x+6,y+23,sub,7)
    def arrow(x,y,x2,y2):
        c.setStrokeColor(HexColor("#546e65"));c.setLineWidth(.9)
        c.line(x,150-y,x2,150-y2)
        if x==x2:
            c.line(x2-2,150-y2+3,x2,150-y2);c.line(x2+2,150-y2+3,x2,150-y2)
        else:
            c.line(x2-3,150-y2-2,x2,150-y2);c.line(x2-3,150-y2+2,x2,150-y2)
    text(3,10,"WHAT THE AGENT COULD OBSERVE",8,True,"#086753")
    box(3,18,109,29,"First file by BM25","At most 4,096 source bytes");box(138,18,109,29,"Local imports","Paths at the base revision")
    arrow(113,32,136,32);arrow(193,48,193,58)
    box(138,60,109,29,"Prior Git changes","Up to 8 per active import")
    box(3,60,109,29,"All candidate paths","Original BM25 positions")
    c.line(138,150-42,125,150-42);arrow(125,42,125,102)
    arrow(57,90,57,102);arrow(193,90,193,102)
    box(3,103,244,28,"Recompute scores with the active import set","Show what entered or left the first five files.")
    text(3,145,"Relevance overlays are optional and used only after ranking.",7)
    c.showPage();c.save()

def capture():
    from playwright.sync_api import sync_playwright
    with ThreadingHTTPServer(("127.0.0.1",0),serve.Handler) as http:
        t=Thread(target=http.serve_forever,daemon=True);t.start()
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(channel="msedge",headless=True)
                page=browser.new_page(viewport={"width":1140,"height":920},device_scale_factor=1.5)
                page.goto(f"http://127.0.0.1:{http.server_port}")
                page.wait_for_function("document.body.dataset.loaded==='Mongoose/19'")
                page.get_by_role("button",name="Target outside top 20").click()
                page.wait_for_function("document.body.dataset.loaded==='Mongoose/17'")
                page.locator("#gold").check();page.locator("#limit").select_option("5")
                page.wait_for_function("document.body.dataset.revealed==='true'")
                page.get_by_role("checkbox",name="lib/query.js").uncheck()
                page.wait_for_function("document.body.dataset.off==='1'")
                assert "current 812" in page.locator("#targets .mono").inner_text()
                scope=page.locator(".layout");box=scope.bounding_box()
                end=page.locator("#rank tr").nth(2).bounding_box()
                page.screenshot(path=str(HERE/"withdrawal.png"),clip=dict(x=box["x"],y=box["y"],width=box["width"],height=end["y"]+end["height"]-box["y"]))
                browser.close()
        finally:http.shutdown();t.join()

if __name__=="__main__":
    diagrams()
    capture()
