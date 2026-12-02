"""Verify the shipped HTML in an offline native Chromium browser, including all three pinned cases."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent


def check(screenshot):
    p=HERE/"pinned-reachability.html"
    errors,requests=[],[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        ctx=browser.new_context(offline=True,viewport={"width":1360,"height":920},device_scale_factor=1)
        tab=ctx.new_page()
        tab.on("pageerror",lambda e:errors.append(str(e)))
        tab.on("request",lambda r:requests.append(r.url))
        tab.goto(p.as_uri())
        text=lambda loc:tab.locator(loc).inner_text()
        click=lambda name:tab.get_by_role("button",name=name,exact=True).click()
        cb=lambda name:tab.get_by_role("checkbox",name=name,exact=True)
        for width,height in [(1360,920),(390,844)]:
            tab.set_viewport_size({"width":width,"height":height})
            tab.locator("#early").click()
            assert "Possible" in text("#headline") and "Best rank 2" in text("#explain")
            assert "Absence is possible" in text("#explain") and text("#placed")=="Replayed rank of F1: 2."
            assert cb("Retain E73").is_checked() and not cb("Retain E73").is_enabled()
            click("Replay worst")
            assert text("#placed")=="Replayed rank of F1: 15."
            click("Replay absence")
            assert text("#placed")=="Replayed rank of F1: absent."
            click("Replay best")
            assert text("#placed")=="Replayed rank of F1: 2."
            click("Use E70")
            assert text("#placed")=="Replayed rank of F1: 7."
            click("Use E52")
            assert cb("Retain E52").is_checked() and not cb("Retain E70").is_checked()
            cb("Pin E70").check()
            assert "Unreachable" in text("#headline") and "Best rank 7" in text("#explain")
            cb("Pin E70").uncheck()
            tab.locator("#file").select_option("6")
            assert "Guaranteed" in text("#headline") and "Best rank 1, worst rank 1" in text("#explain")
            assert not tab.locator("#absentplay").is_enabled()
            click("Replay worst")
            assert text("#placed")=="Replayed rank of F6: 1."
            tab.locator("#tie").click()
            assert "Unreachable" in text("#headline") and "Best rank 3" in text("#explain")
            tab.locator("#none").click()
            assert "Possible" in text("#headline") and "Best rank 1" in text("#explain")
            click("Use E106")
            assert text("#placed")=="Replayed rank of F11: 1."
            tab.locator("#adverse").click()
            assert "Possible" in text("#headline") and "Best rank 3, worst rank 8" in text("#explain")
            assert "A pinned search always retains this file." in text("#explain")
            click("Worst E70")
            assert text("#placed")=="Replayed rank of F1: 8."
            assert cb("Retain E52").is_checked() and cb("Retain E61").is_checked() and cb("Retain E70").is_checked() and cb("Retain E73").is_checked()
            click("Use E52")
            assert text("#placed")=="Replayed rank of F1: 3."
            for key,n in [("swe-agent",73),("mimo-a",16),("mimo-b",18),("swe",139)]:
                tab.locator("#dataset").select_option(key)
                assert tab.locator("#episode option").count()==n
                assert tab.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            tab.locator("#early").click()
            for id in ["#width","#end","#depth"]:
                tab.locator(id).select_option("1")
            tab.locator("#file").select_option("24")
            assert "Unreachable" in text("#headline") and "Every allowed replay omits" in text("#explain")
        if screenshot:
            tab.set_viewport_size({"width":1360,"height":900})
            tab.locator("#early").click()
            tab.screenshot(path=str(HERE/"preview.png"))
        browser.close()
    assert requests==[p.as_uri()] and not errors
    return dict(html_sha256=sha256(p.read_bytes()).hexdigest(),network_requests=0,javascript_errors=0,
                viewports=[1360,390],datasets=4,early_witness={"52":2,"70":7},late_pinned_rank=7,
                tie_pin_rank=3,tie_free_rank=1,adverse_best=3,adverse_worst=8,pinned_F6_guaranteed_rank=1)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--screenshot",action="store_true")
    a=cli.parse_args()
    result=check(a.screenshot)
    dest=HERE/"browser.json"
    if a.verify:
        assert json.loads(dest.read_bytes())==result
    else:
        dest.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(result)
