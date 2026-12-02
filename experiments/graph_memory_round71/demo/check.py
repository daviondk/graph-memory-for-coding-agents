"""Verify every visible case, file, and pin combination in the shipped offline browser."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
from make import HERE, SCENES

sys.path.insert(0,str(HERE.parent/"groups"))
from study import oracle
from group_rank import source_mask


def check(screenshot):
    cases = json.loads((HERE.parent/"groups/results.json").read_bytes())["examples"]
    html = HERE/"grouped-replay.html"
    errors, requests, checks = [], [], 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(offline=True, viewport=dict(width=1220,height=1000), device_scale_factor=1)
        tab = ctx.new_page()
        tab.on("pageerror", lambda err: errors.append(str(err)))
        tab.on("request", lambda req: requests.append(req.url))
        tab.goto(html.as_uri())
        for i, (key, _, _) in enumerate(SCENES):
            case = cases[key]
            es, groups = case["events"], case["blocks"]
            for bits in range(1 << len(groups)):
                pins = source_mask(groups, bits)
                for mode in (False, True):
                    order_blocks = groups if mode else [1 << j for j in range(len(es))]
                    ranks, worlds = oracle(es, order_blocks, bits if mode else pins)
                    actual = tab.evaluate("""([i, fixed, mode, ids]) => {initScene(i); pins=fixed;
                      return ids.map(p => {file=p; return extremes(mode);});}""", [i,pins,mode,list(ranks)])
                    for (p, expected), v in zip(ranks.items(), actual, strict=True):
                        assert (v["low"],v["high"],v["absent"]) == expected
                        assert worlds[v["best"]][v["low"]-1] == worlds[v["worst"]][v["high"]-1] == p
                        assert v["worlds"] == len(worlds)
                        checks += 1
        for width, height in ((1220,1000),(390,844)):
            tab.set_viewport_size(dict(width=width,height=height))
            tab.evaluate("initScene(0)")
            assert tab.locator("#stat1").inner_text() == "Guaranteed in top 3"
            tab.locator("#worst0").click()
            assert "ranks 8" in tab.locator("#current").inner_text() and "splits a group" in tab.locator("#validity").inner_text()
            tab.locator("#worst1").click()
            assert "ranks 2" in tab.locator("#current").inner_text()
            tab.get_by_role("checkbox",name="Require group 1").check()
            assert "1 legal replay." in tab.locator("#scope1").inner_text()
            tab.locator("#scene").select_option("1")
            tab.locator("#best0").click()
            assert "ranks 3" in tab.locator("#current").inner_text()
            tab.locator("#grpMode").click()
            assert "ranks 4" in tab.locator("#current").inner_text()
            tab.get_by_role("button",name="Withdraw group").first.click()
            assert "is absent" in tab.locator("#current").inner_text()
            assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if screenshot:
            tab.set_viewport_size(dict(width=1220,height=900))
            tab.evaluate("initScene(0)")
            tab.locator("#worst0").click()
            tab.evaluate("scrollTo(0,0)")
            tab.screenshot(path=str(HERE/"preview.png"),full_page=True)
        browser.close()
    assert not errors and requests == [html.as_uri()]
    return dict(file_pin_policy_checks=checks, viewports=[1220,390], network=0, javascript_errors=0,
                html_sha256=sha256(html.read_bytes()).hexdigest())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--screenshot",action="store_true")
    args = cli.parse_args()
    facts=check(args.screenshot)
    path=HERE/"verification.json"
    if args.verify:
        assert json.loads(path.read_bytes())==facts
    else:
        path.write_bytes((json.dumps(facts,indent=2)+"\n").encode())
    print(facts)
