"""Exercise every exhibit state in Chromium and render a compact mobile snapshot."""
import argparse
from io import BytesIO
from threading import Thread

from serve import Handler, HERE, ThreadingHTTPServer
from engine import CASES, PLANS, SCOPES, world


def checked_state(page, case, scope, plan, oracle):
    mark = "/".join((case,scope,plan))
    page.locator('#workspace[data-state="' + mark + '"]').wait_for()
    assert page.locator("#request-title").inner_text() == f"Read {oracle['file']} at step {oracle['step']}"
    assert int(page.locator("#answer-count").inner_text()) == len(oracle["answer"])
    assert page.locator("#strip b").count() == oracle["latest"]+1
    assert page.locator("#strip b.is-latest").get_attribute("title").startswith("S"+str(oracle["latest"]))
    assert page.locator("#strip b.is-returned").count() == len(oracle["answer"])
    cards = page.locator("#answer-list article")
    assert cards.count() == len(oracle["answer"])
    for i, record in enumerate(oracle["answer"]):
        card = cards.nth(i)
        assert card.locator("strong").inner_text() == "S"+str(record["source"])
        assert card.locator("li").all_text_contents() == record["files"]
        assert card.locator("li.target").inner_text() == oracle["file"]
        assert card.locator("code").text_content() == " · ".join(record["ids"])
    for p, row in zip(oracle["plans"], page.locator("#plans tr").all(), strict=True):
        assert row.locator("th").inner_text() == p["name"]
        assert row.locator("td").all_text_contents() == [str(p[k]) for k in ("selects","rows","blob_bytes","key_bytes","modeled_bytes")]
        assert row.locator("input").is_checked() == (p["name"]==plan)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def run(base, channel, capture):
    from playwright.sync_api import sync_playwright
    oracle = {(c,s,p):world(c,s,p) for c in CASES for s in SCOPES for p in PLANS}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel,headless=True)
        try:
            for width,height in ((1200,850),(390,844)):
                page = browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
                errors=[]
                page.on("pageerror",lambda err:errors.append(str(err)))
                page.goto(base,wait_until="networkidle")
                checked_state(page,"old","history","PlusByte", oracle["old","history","PlusByte"])
                if width==390 and capture:
                    from PIL import Image,ImageStat
                    png = page.screenshot(full_page=True,animations="disabled")
                    shot = Image.open(BytesIO(png)).convert("RGB")
                    assert shot.width == width and shot.height>=height and min(ImageStat.Stat(shot).stddev)>25
                    shot.save(HERE/"snapshot.webp","WEBP",quality=88,method=6)
                for case in CASES:
                    page.locator("#example").select_option(case)
                    for scope in SCOPES:
                        page.locator(f'input[name=scope][value={scope}]').locator("..").click()
                        for plan in PLANS:
                            page.locator(f'input[name=plan][value={plan}]').check()
                            checked_state(page,case,scope,plan,oracle[case,scope,plan])
                page.goto(base+"?case=multiple&scope=history&plan=UniformParts",wait_until="networkidle")
                checked_state(page,"multiple","history","UniformParts",oracle["multiple","history","UniformParts"])
                page.locator(".source summary").first.click()
                assert page.locator(".source code").first.is_visible()
                assert not errors,errors
                page.close()
        finally:
            browser.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--capture",action="store_true",help="Recreate snapshot.webp at mobile width.")
    cli.add_argument("--channel",help="Installed Playwright Chromium channel, e.g. msedge.")
    args=cli.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            run(f"http://127.0.0.1:{server.server_port}/",args.channel,args.capture)
        finally:
            server.shutdown()
            thread.join()
    print("Verified 24 SQLite-backed states at both desktop and mobile widths, source IDs, query costs and deep links.")

