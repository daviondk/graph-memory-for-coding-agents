"""Exercise the file opened as a local page in Chromium with the network disabled."""
import argparse
import hashlib
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent


def run(screenshot):
    p=HERE/"file-reachability.html"
    errors,requests=[],[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        ctx=browser.new_context(offline=True,viewport={"width":1360,"height":920},device_scale_factor=1)
        page=ctx.new_page()
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: requests.append(r.url))
        page.goto(p.as_uri())
        text=lambda loc:page.locator(loc).inner_text()
        for width,height in [(1360,920),(390,844)]:
            page.set_viewport_size({"width":width,"height":height})
            page.locator("#collective").click()
            assert text("#headline")=="F12 can reach rank 1."
            assert "F12" in text("#top") and page.locator("#events input:checked").count()==2
            page.get_by_role("checkbox",name="Retain E48").uncheck()
            assert text("#placed")=="Current rank of F12: 3."
            page.get_by_role("button",name="Use E48").click()
            assert text("#placed")=="Current rank of F12: 4."
            page.locator("#all").click()
            assert page.locator("#events input:checked").count()==3
            page.locator("#changing").click()
            assert text("#headline")=="F12 cannot enter the top 1."
            rows=page.locator("#steps tr")
            assert rows.nth(0).locator("td").nth(2).inner_text()=="F11"
            assert rows.nth(1).locator("td").nth(2).inner_text()=="F13"
            page.get_by_role("button",name="Use E109").click()
            assert "F13" in text("#top") and text("#placed")=="Current rank of F12: 2."
            page.locator("#depth").select_option("2")
            assert text("#headline")=="F12 can reach rank 2."
            page.locator("#end").select_option("1")
            assert text("#headline")=="F12 is absent from this window."
            for panel,n in [("mimo68",16),("mimo69",18),("swe",139)]:
                page.locator("#dataset").select_option(panel)
                assert page.locator("#episode option").count()==n
                page.locator("#width").select_option("16")
                assert page.locator("#events input").count()>=1
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if screenshot:
            page.set_viewport_size({"width":1360,"height":880})
            page.locator("#collective").click()
            page.screenshot(path=str(HERE/"preview.png"))
        browser.close()
    assert requests==[p.as_uri()] and not errors
    return {"html_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"offline":True,"network_requests":0,
            "javascript_errors":0,"viewports":[1360,390],"datasets":3,
            "combined_rank":1,"rank_after_removing_E48":3,"E48_alone_rank":4,
            "blocked_rank":2,"blockers_by_latest":{"E106":"F11","E109":"F13"}}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--screenshot",action="store_true")
    a=cli.parse_args()
    results=run(a.screenshot)
    target=HERE/"browser.json"
    if a.verify:
        assert json.loads(target.read_bytes())==results
    else:
        target.write_text(json.dumps(results,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(results)
