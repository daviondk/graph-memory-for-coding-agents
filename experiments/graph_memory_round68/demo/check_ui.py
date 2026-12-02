"""Exercise the standalone file in an offline Chromium context and capture its single-screen walkthrough."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent


def run(preview):
    html=HERE/"search-event-memory.html"
    errors=[];requests=[]
    checked={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        ctx=browser.new_context(viewport={"width":1430,"height":920},offline=True)
        page=ctx.new_page()
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: requests.append(r.url))
        page.goto(html.as_uri())
        assert page.locator("#state option").count()==528
        for width,height in ((1430,920),(390,844)):
            page.set_viewport_size({"width":width,"height":height})
            for label,actual,cheap in (("Hidden candidate","1 → 129 → 130","1 → 129 → 2"),
                                       ("Restored search","1 → 53 → 134","1 → 2 → 27"),
                                       ("Shared evidence","1 → 4947 → 5263","1 → 5263 → 2")):
                page.get_by_role("button",name=label).click()
                for selector in ("#full-ranks","#compact-ranks"):
                    assert page.locator(selector).inner_text()==actual
                assert page.locator("#cheap-ranks").inner_text()==cheap
                assert page.locator("#cheap-status").inner_text()=="Different from full"
                assert page.locator("#evidence tr").count()>0
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                checked[label]=[actual,cheap]
            page.get_by_role("button",name="Restored search").click()
            page.locator("#rule").select_option("drop")
            assert page.locator("#full-ranks").inner_text()=="1 → 2 → 27"
            page.locator("#events input[value='42']").uncheck()
            assert page.locator("#full-ranks").inner_text()=="1 → 53 → 2"
            page.locator("#window").select_option("retained")
            assert page.locator("#events input:checked").count()==0
            page.locator("#state").select_option(index=0)
            assert page.locator("#events input:checked").count()==0
        if preview:
            page.set_viewport_size({"width":1430,"height":920})
            page.get_by_role("button",name="Restored search").click()
            page.screenshot(path=str(HERE/"preview.png"))
        browser.close()
    assert requests==[html.as_uri()] and not errors
    return dict(html_sha256=sha256(html.read_bytes()).hexdigest(),cases=528,verified_presets=checked,viewports=[1430,390],
        chromium_offline=True,network_requests=0,javascript_errors=0,restore_toggle_verified=True,withdraw_checkbox_verified=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--preview",action="store_true")
    args=cli.parse_args()
    facts=run(args.preview)
    data=(json.dumps(facts,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"browser-check.json"
    if args.verify:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print("Offline Chrome verified all three presets and controls at 1430px and 390px.")
