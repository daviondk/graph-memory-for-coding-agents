"""Build the ICDE working draft with a live exhibit image, or verify its pages and numerical evidence."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import fitz

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
PDF=HERE/"paper.pdf"

def capture(directory):
    from playwright.sync_api import sync_playwright
    from PIL import Image
    service=subprocess.Popen([sys.executable,"-B",str(ROUND/"exhibit/serve.py"),"--port","0"],
                             stdout=subprocess.PIPE,text=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    try:
        url=service.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        with sync_playwright() as pw:
            binary=os.getenv("PAPER_CHROMIUM") or next((p for p in [
                "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                "C:/Program Files/Google/Chrome/Application/chrome.exe"] if Path(p).exists()),None)
            browser=pw.chromium.launch(headless=True,executable_path=binary)
            page=browser.new_page(viewport={"width":1120,"height":960},device_scale_factor=1.5)
            page.goto(url)
            page.wait_for_function("document.querySelector('#raw').href.includes('world=31')")
            page.locator("#groups input").nth(1).uncheck()
            page.wait_for_function("document.querySelector('#raw').href.includes('world=29')")
            assert "2294396424787878" in page.locator("#top").inner_text()
            page.locator(".layout").screenshot(path=str(directory/"capture.png"))
            browser.close()
        with Image.open(directory/"capture.png") as im:
            im.convert("RGB").save(directory/"exhibit.jpg",quality=88,optimize=True)
    finally:
        service.terminate()
        service.wait(timeout=12)

def build():
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".draft-") as work:
        tmp=Path(work)
        capture(tmp)
        shutil.copyfile(HERE/"paper.tex",tmp/"paper.tex")
        env=dict(os.environ,SOURCE_DATE_EPOCH="1")
        subprocess.run(["tectonic","--only-cached","paper.tex"],cwd=tmp,env=env,check=True)
        checks(tmp/"paper.pdf")
        shutil.copyfile(tmp/"paper.pdf",PDF)

def checks(pdf):
    d=fitz.open(pdf)
    assert len(d)==4 and all(tuple(p.rect)==(0.0,0.0,612.0,792.0) for p in d)
    texts=[]
    for p in d:
        raw=p.get_text()
        assert len(raw.split())>150
        texts.append(raw)
        for image in p.get_image_info():
            assert p.rect.contains(fitz.Rect(image["bbox"]))
        for word in p.get_text("words"):
            x0,y0,x1,y1=word[:4]
            assert min(x0,y0)>=0 and x1<=p.rect.width and y1<=p.rect.height
        for font in p.get_fonts():
            assert d.extract_font(font[0])[3],"Unembedded font"
    text=" ".join(" ".join(texts).split())
    for term in ["189.65","299.75","187.31","265.57","ACKNOWLEDGMENTS","REFERENCES","OpenAI Codex","authorship"]:
        assert term.lower() in text.lower(),term
    assert any(p.get_images(full=True) for p in d)
    assert "??" not in text and "\ufffd" not in text
    d.close()
    cohort=json.loads((ROUND/"cert/relative/summary.json").read_bytes())["claude"]
    order=("All","One","Relative")
    for sc,expected,n in [("single",[643.20,299.75,189.65],97),("changed",[621.65,764.25,911.15],289),
                          ("all",[634.35,2912.75,2369.90],1560)]:
        row=cohort[sc]
        assert [round(row["timing_us"][m]["p95"],2) for m in order]==expected
        assert row["tasks"]==97 and row["work"]["files"]==n
    q=cohort["single"]
    assert [q["peak_bytes"][m]["p95"] for m in order]==[32584,28324,14796]
    assert q["paired_us"]["Relative-One"]["wins"]==85 and q["work"]["worlds"]==20062
    out=json.loads((ROUND/"cert/routing/summary.json").read_bytes())["prospective"]
    for k,data in out.items():
        mixture=data["equal_single_all"]
        assert mixture["tasks"]=={"moatless":73,"codestory":7}[k]
        assert round(mixture["times_us"]["Route"]["mean"],2)=={"moatless":187.31,"codestory":124.77}[k]
        assert round(mixture["times_us"]["All"]["mean"],2)=={"moatless":265.57,"codestory":183.07}[k]
    assert out["moatless"]["equal_single_all"]["paired_route_minus_us"]["All"]["wins"]==73
    assert out["moatless"]["last"]["selection"]["query_misses"]==23
    sys.path.insert(0,str(ROUND/"exhibit"))
    from serve import Archive
    a=Archive()
    try:
        uid=a.default
        row=a.items[uid]
        target=row["target"]
        for mask,suffix,score in [(31,"28650",2106),(29,"87878",1365)]:
            obj=a.compare(uid,"single",target,mask)
            assert obj["files"][0]["worlds"]==8 and obj["worlds"]==32
            assert obj["sql"]["top"][1]["id"].endswith(suffix) and obj["sql"]["top"][1]["score"]==score
            assert obj["sql"]["top"][0]["id"].endswith("42131") and obj["sql"]["rows"]==39
        assert len(a.compare(uid,"all",target,29)["files"])==32
    finally:
        a.sql.close()
    print("Verified four IEEE Letter pages, embedded image and fonts, both ranking scenarios, paired task panels and timing table.")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build",action="store_true")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if args.build:
        build()
    else:
        checks(PDF)
