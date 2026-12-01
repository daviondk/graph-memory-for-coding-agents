"""Draw the graph API schematic and capture the English viewer at the measured tie."""
from pathlib import Path
import math
import reportlab
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
for name,ttf in (("GraphLabel","Vera.ttf"),("GraphBold","VeraBd.ttf")):
    pdfmetrics.registerFont(TTFont(name,str(Path(reportlab.__file__).parent/"fonts"/ttf)))
navy=HexColor("#243743")
teal=HexColor("#116456")
gray=HexColor("#62717b")
c=Canvas(str(HERE/"architecture.pdf"),pagesize=(250,103),invariant=True,initialFontName="GraphLabel")
def box(x,y,w,h,fill,head,lines):
    c.setLineWidth(.7);c.setStrokeColor(gray);c.setFillColor(HexColor(fill));c.roundRect(x,y,w,h,4,fill=1)
    c.setFillColor(navy);c.setFont("GraphBold",8);c.drawString(x+6,y+h-12,head)
    c.setFont("GraphLabel",7)
    for i,line in enumerate(lines):c.drawString(x+6,y+h-24-9*i,line)
def arrow(x1,y1,x2,y2):
    c.setLineWidth(.8);c.setStrokeColor(teal);c.line(x1,y1,x2,y2)
    a=math.atan2(y2-y1,x2-x1)
    for sign in (-1,1):
        angle=a+sign*.44
        c.line(x2,y2,x2-5*math.cos(angle),y2-5*math.sin(angle))
box(2,38,86,42,"#edf3f5","SQLite source",["Event bodies","Per-file postings"])
box(158,38,90,42,"#e8f4ee","Client",["Exact retained scores","Omitted-score bounds"])
arrow(156,66,90,66);arrow(90,47,156,47)
c.setFillColor(navy);c.setFont("GraphLabel",6.4);c.drawCentredString(123,70,"anchor on miss");c.drawCentredString(123,51,"tied frontier")
c.setFillColor(navy);c.setFont("GraphBold",7.5);c.drawCentredString(124,92,"Confirmed Git event with distinct file IDs")
arrow(108,89,44,81);arrow(138,89,202,81)
arrow(202,37,202,27)
c.setFillColor(navy);c.setFont("GraphLabel",7.1);c.drawRightString(246,18,"Current client tie order")
c.setFont("GraphBold",7.6);c.drawRightString(246,5,"Ordered (file ID, score) pairs")
c.showPage();c.save()

with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":485,"height":920},device_scale_factor=2,offline=True)
    page.goto((HERE.parent/"frontier_cache/demo-en.html").as_uri())
    page.locator("#case").select_option(index=1)
    a=page.locator("#path").bounding_box()
    b=page.locator("#decision").bounding_box()
    page.screenshot(path=str(HERE/"viewer.png"),clip={"x":17,"y":a["y"]-6,"width":451,"height":b["y"]+b["height"]-a["y"]+11})
    assert "11" in page.locator("#players").inner_text() and "from memory" in page.locator("#decision").inner_text().lower()
    browser.close()

import json
from pathlib import Path
ledger=json.loads((HERE.parent/"frontier_buffer/results.json").read_bytes())
canvas=Canvas(str(HERE/"refill-work.pdf"),pagesize=(250,148),invariant=True,initialFontName="GraphLabel")
rows=[("Main","r60"),("Earlier holdout","r59"),("Replication","replication"),("Seed-pair","seed_pair")]
origin=117
scale=.125
def marker(x0,x1,y,color):
    canvas.setFillColor(HexColor(color))
    canvas.rect(min(x0,x1),y,abs(x0-x1),6,stroke=0,fill=1)
canvas.setFillColor(navy);canvas.setFont("GraphBold",7.5);canvas.drawString(2,137,"Change in wire bytes per 100 queries, depth 16 vs. 8")
for i,(label,key) in enumerate(rows):
    v=ledger[key+"/1024/lexicographic/16"]["total"]
    neg=v["avoided_delta"]/v["queries"]*100
    plus=v["both_delta"]/v["queries"]*100
    new=v["added_delta"]/v["queries"]*100
    y=114-i*17
    canvas.setFillColor(navy);canvas.setFont("GraphLabel",7.0);canvas.drawString(2,y,label)
    marker(origin,origin+neg*scale,y,"#307c76")
    marker(origin,origin+plus*scale,y,"#b26f36")
    marker(origin+plus*scale,origin+(new+plus)*scale,y,"#dab07d")
    canvas.setFillColor(navy);canvas.setFont("GraphBold",7)
    canvas.drawRightString(247,y,f"{v['delta_vs_8']*100/v['queries']:+.0f}")
canvas.setFont("GraphLabel",6.3);canvas.setFillColor(gray)
canvas.drawRightString(247,126,"Net")
canvas.setStrokeColor(gray);canvas.setLineWidth(.5)
canvas.line(origin,59,origin,123)
for x,val in [(origin-400*scale,"-400"),(origin,"0"),(origin+400*scale,"+400")]:
    canvas.line(x,57,x,54);canvas.drawCentredString(x,45,val)
canvas.setFont("GraphLabel",6.8);canvas.setFillColor(navy);canvas.drawString(2,28,"Saved when an RPC disappears")
canvas.drawString(2,17,"Larger replies on shared RPCs")
canvas.drawString(2,6,"Newly necessary RPCs")
for xy,cl in [(28,"#307c76"),(17,"#b26f36"),(6,"#dab07d")]:
    marker(132,152,xy,cl)
canvas.showPage();canvas.save()
