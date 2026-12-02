"""Verify mobile/desktop interactions and capture the English paper screenshots."""
import argparse
from http.server import ThreadingHTTPServer
from io import BytesIO
from threading import Thread

from playwright.sync_api import sync_playwright

from engine import CASES,HERE,PLANS,world
from serve import Handler


def match(page, data):
    page.wait_for_function(
        "([step,plan,n])=>document.querySelector('#read').textContent.endsWith(' '+step)"
        " && document.querySelector('#receipt-title').textContent.startsWith(plan+' ·')"
        " && document.querySelectorAll('#comparison tr').length===n",
        arg=[data["step"],data["plan"],len(PLANS)])
    rows = page.locator("#comparison tr")
    for i,rec in enumerate(data["comparison"]):
        assert rows.nth(i).locator("input").input_value()==rec["name"]
        assert rows.nth(i).locator("td").all_text_contents()==[
            f"{rec['used']} B",str(rec["selects"]),str(rec["rows"]),f"{rec['blob']} B",f"{rec['exchange']} B"]
    answers = page.locator(".source")
    assert answers.count()==len(data["answer"])
    for i,rec in enumerate(data["answer"]):
        assert answers.nth(i).locator("b").inner_text()==f"S{rec['source']}"
        assert answers.nth(i).locator("li span").all_text_contents()==rec["files"]
    assert page.locator("#cap").inner_text()==f"used of {data['cap']} B"
    assert page.locator("#sql-details").is_visible()==bool(data["selected"]["selects"])
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def check(base, channel, capture):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=channel,headless=True)
        try:
            for width,height in [(1130,875),(390,844)]:
                page=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.goto(base,wait_until="networkidle")
                match(page,world())
                for case,(_,_,label,_) in CASES.items():
                    page.locator(f'#cases [data-case="{case}"]').click()
                    match(page,world(None,CASES[case][3],case))
                    for plan in PLANS:
                        page.locator(f'#comparison input[value="{plan}"]').check()
                        data=world(None,plan,case)
                        match(page,data)
                        if capture and width>1000 and (case,plan) in [
                                ("dictionary","HybridLRU"),("memo","QueryMemo"),("sketch","HybridLRU")]:
                            from PIL import Image
                            png=page.screenshot(full_page=True,animations="disabled")
                            image=Image.open(BytesIO(png)).convert("RGB")
                            dest={"dictionary":"snapshot.webp","memo":"memo.webp","sketch":"sketch.webp"}[case]
                            image.save(HERE/dest,"WEBP",quality=89,method=6)
                page.goto(base+"?case=memo&step=40&plan=QueryMemo",wait_until="networkidle")
                match(page,world(40,"QueryMemo","memo"))
                page.locator("#sql-details summary").click()
                assert "SELECT p.source" in page.locator("#statement").inner_text()
                page.locator("#open").select_option("8")
                match(page,world(8,"QueryMemo","memo"))
                page.go_back()
                match(page,world(40,"QueryMemo","memo"))
                assert not errors,errors
                page.close()
        finally:
            browser.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--channel",default="msedge")
    cli.add_argument("--capture",action="store_true")
    args=cli.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            check(f"http://127.0.0.1:{server.server_port}/",args.channel,args.capture)
        finally:
            server.shutdown()
            thread.join()
    print("Three native cases, all six plans, desktop/mobile, SQL receipt and deep links passed.")
