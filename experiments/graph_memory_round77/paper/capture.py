"""Capture the two displayed SQL-backed outcomes from the running local pinning exhibit."""
from io import BytesIO
from pathlib import Path
import sys
from PIL import Image
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
url=sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:8777/pins"
with sync_playwright() as pw:
    binary=next((str(Path(p)) for p in ("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        "C:/Program Files/Google/Chrome/Application/chrome.exe") if Path(p).exists()),None)
    browser=pw.chromium.launch(headless=True,executable_path=binary)
    try:
        page=browser.new_page(viewport={"width":1100,"height":850},device_scale_factor=1.5)
        page.goto(url)
        images=[]
        for button,headline,detail in (("Keep G6","19 file mentions","G6 kept"),
                                      ("Keep both","Rank 2 is unreachable","G4, G6")):
            page.get_by_role("button",name=button,exact=True).click()
            page.wait_for_function("([h,d])=>headline.textContent===h && detail.textContent.includes(d)",arg=[headline,detail])
            if button=="Keep G6":
                assert "F14" in page.locator("tr.target").inner_text()
            panel=page.locator("#panel").bounding_box()
            msg=page.locator("#detail").bounding_box()
            clip=dict(x=panel["x"],y=panel["y"],width=panel["width"],height=msg["y"]+msg["height"]-panel["y"]+5)
            images.append(Image.open(BytesIO(page.screenshot(clip=clip))).convert("RGB"))
        final=Image.new("RGB",(images[0].width,sum(im.height for im in images)+6),"white")
        final.paste(images[0],(0,0)); final.paste(images[1],(0,images[0].height+6))
        final.save(HERE/"pins.png",optimize=True)
    finally:
        browser.close()
