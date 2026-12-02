"""Verify the standalone page against Fraction rankings. Optional actual browser check."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import sys

from build import HERE, case


def oracle(data):
    legal = []
    baseline = None
    for flags in product((False,True), repeat=len(data["optional"])):
        mask = sum((1 << j) for j, flag in enumerate(flags) if flag)
        removed_events = sum(g for g, flag in zip(data["optional"], flags) if flag)
        assert not removed_events & data["fixed"]
        scores, last = Counter(), {}
        mentions = 0
        for seq, (width, paths) in enumerate(data["events"]):
            if (1 << seq) & removed_events:
                mentions += len(paths)
            else:
                for pos, path in enumerate(paths):
                    scores[path] += Fraction(1, width)
                    last[path] = (-seq, pos)
        order = sorted(scores, key=lambda p: (-scores[p], last[p]))
        if not mask:
            baseline = order
        if order[1:2] == [data["target"]]:
            legal.append((sum(flags), mentions, mask))
    return baseline, legal


def solve(feasible, g, m):
    return min(feasible, key=lambda r:(g*r[0] + m*r[1], *r))


def browser_check(pagefile, data, feasible, before):
    from playwright.sync_api import sync_playwright
    candidates = [Path(s) for s in (
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        "C:/Program Files/Google/Chrome/Application/chrome.exe")]
    override = next((str(path) for path in candidates if path.exists()), None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=override,
                                     args=["--disable-background-networking", "--disk-cache-size=1"])
        try:
            page = browser.new_page(viewport={"width":1100, "height":760})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("http**://**/*", lambda route: route.abort())
            page.goto(pagefile.as_uri())
            def check(g,m):
                fields = page.evaluate("""() => [
                    Number(document.querySelector('#ng').textContent),
                    Number(document.querySelector('#nm').textContent),
                    Number(document.querySelector('#witness').dataset.mask)]""")
                assert tuple(fields) == solve(feasible,g,m)
                assert page.locator("#ranks tr").nth(1).locator("td").nth(2).inner_text() == f"F{data['target']:02d}"
                assert page.locator("#sources .out").count() == fields[0]
                assert page.locator("#sources tr").last.locator("td").last.inner_text() == "Always retained"
            check(0,1)
            page.get_by_role("button", name="Fewest groups").click()
            check(1,0)
            assert page.locator("#short").get_attribute("aria-pressed") == "true"
            page.get_by_role("button", name="Fewest file mentions").click()
            check(0,1)
            page.locator("#gprice").focus()
            page.keyboard.press("End")
            check(24,1)
            page.locator("#mprice").focus()
            page.keyboard.press("Home")
            check(24,0)
            page.keyboard.press("ArrowRight")
            check(24,1)
            panels = page.locator("details")
            assert panels.count() == 8
            panels.first.locator("summary").click()
            assert panels.first.locator(".events").is_visible()
            assert page.locator("#attained").inner_text() == f"F{data['target']:02d} moves from rank {before} to rank 2."
            outputs = page.evaluate("""() => {
                const rows=[];
                for(let g=0;g<=24;g++) for(let m=0;m<=5;m++) {
                    document.querySelector('#gprice').value=g;
                    const slider=document.querySelector('#mprice');
                    slider.value=m;slider.dispatchEvent(new Event('input',{bubbles:true}));
                    rows.push([g,m,Number(document.querySelector('#ng').textContent),
                        Number(document.querySelector('#nm').textContent),Number(document.querySelector('#witness').dataset.mask)]);
                }
                return rows;
            }""")
            assert len(outputs) == 150
            for g,m,n_groups,mentions,mask in outputs:
                assert solve(feasible,g,m) == (n_groups,mentions,mask)
            page.set_viewport_size({"width":390, "height":840})
            page.get_by_role("button", name="Fewest file mentions").click()
            check(0,1)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors,errors
        finally:
            browser.close()


def main():
    pagefile = HERE / "index.html"
    raw = pagefile.read_text(encoding="utf-8")
    match = re.search('<script type="application/json" id="case">(.+?)</script>', raw)
    data = json.loads(match[1])
    assert data == case()
    assert sum(data["optional"], data["fixed"]) == (1 << len(data["events"]))-1
    original, feasible = oracle(data)
    before = original.index(data["target"])+1
    shortest, cheapest = solve(feasible,1,0), solve(feasible,0,1)
    assert shortest == (4,59,102) and cheapest == (5,42,121)
    frontier = [r for r in feasible if not any((s[0] <= r[0] and s[1] <= r[1] and s[:2] != r[:2]) for s in feasible)]
    assert set(frontier) == {shortest, cheapest}
    counts = Counter(solve(feasible,g,m) for g,m in product(range(25),range(6)))
    results = dict(file_alias=f"F{data['target']:02d}", original_rank=before,
                   worlds=2**len(data["optional"]), feasible=len(feasible), prices=150,
                   objectives={"groups":shortest, "mentions":cheapest},
                   masks_across_prices={str(obj[2]):n for obj,n in counts.items()},
                   sha256=sha256(pagefile.read_bytes()).hexdigest())
    record = (json.dumps(results,indent=2,sort_keys=True)+"\n").encode()
    if "--browser" in sys.argv:
        browser_check(pagefile,data,feasible,before)
        print("Browser passed preset clicks, keyboard controls, all 150 price pairs, evidence expansion and mobile width.")
    if "--verify" in sys.argv:
        assert (HERE/"verification.json").read_bytes() == record
    else:
        (HERE/"verification.json").write_bytes(record)
    print(results)


if __name__ == "__main__":
    main()
