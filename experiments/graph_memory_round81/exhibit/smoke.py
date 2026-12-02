"""Rebuild literal rational histories and exercise the real HTTP and browser entry points."""
import argparse
from collections import defaultdict
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from serve import CONTRACTS, HERE, SCENES, inputs


def fetch(url):
    with urlopen(url, timeout=10) as response:
        return response.read()


def rational(case, world):
    events,fixed,groups = case
    active = fixed
    for j,g in enumerate(groups):
        if world & (1 << j):
            active |= g
    scores = defaultdict(Fraction)
    last = {}
    for i,(den,paths) in enumerate(events):
        if active & (1 << i):
            for j,p in enumerate(paths):
                scores[str(p)] += Fraction(1,den)
                last[str(p)] = (i,-j)
    order = sorted(scores, key=lambda p:(scores[p],last[p]),reverse=True)
    return order, scores


def signature(order, mode):
    if mode == "leader":
        return order[0]
    return tuple(order[:3]) if mode == "ordered" else frozenset(order[:3])

def severity(full, current, mode):
    if mode == "leader":
        return current.index(full[0]) if full[0] in current else len(full)
    if mode == "set":
        return len(set(full[:3]) - set(current[:3]))
    return sum(i >= len(current) or current[i] != path for i, path in enumerate(full[:3]))


def verify_http(url):
    assert b"Which sources" in fetch(url)
    assert json.loads(fetch(url+"/api/catalog"))["scenes"] == list(SCENES)
    cases = {uid:c for uid,panel,task,c in inputs() if uid in SCENES}
    checks = 0
    for uid,case in cases.items():
        events,fixed,groups = case
        prices = [sum(len(paths) for i,(_,paths) in enumerate(events) if g & (1<<i)) for g in groups]
        all_masks = range(1<<len(groups))
        ordered = {m:rational(case,m) for m in all_masks}
        full = ordered[len(all_masks)-1][0]
        for mode in CONTRACTS:
            answer = signature(full,mode)
            matches = {m:signature(rank,mode)==answer for m,(rank,scores) in ordered.items()}
            damage = {m:severity(full,rank,mode) for m,(rank,scores) in ordered.items()}
            allowed = {p:[m for m in all_masks if m&p==p] for p in all_masks}
            valid = [p for p,worlds in allowed.items() if all(matches[w] for w in worlds)]
            for objective in ("groups","mentions"):
                def cost(mask):
                    return mask.bit_count() if objective=="groups" else sum(c for j,c in enumerate(prices) if mask & (1<<j))
                best = min(valid,key=lambda m:(cost(m),m))
                for p,worlds in allowed.items():
                    for m in worlds:
                        query = urlencode({"id":uid,"mode":mode,"price":objective,"protected":p,"retained":m})
                        got = json.loads(fetch(url+"/api/query?"+query))
                        assert got["optimum"]["mask"]==best and got["optimum"][objective]==cost(best)
                        assert got["compatible"]==len(worlds) and got["failures"]==sum(not matches[w] for w in worlds)
                        if got["failures"]:
                            assert got["worst"] == min(worlds, key=lambda w:(-damage[w],w))
                        else:
                            assert got["worst"] is None
                        assert {w["mask"] for w in got["worlds"] if w["allowed"]}==set(worlds)
                        assert [(w["mask"],w["errors"],w["top"]) for w in got["worlds"]]==[
                            (v,damage[v],ordered[v][0][:3]) for v in all_masks]
                        ids, scores = ordered[m]
                        assert [r["id"] for r in got["current_rank"]]==ids
                        for item in got["current_rank"]:
                            path = item["id"]
                            assert Fraction(item["score"],got["scale"])==scores[path]
                            assert item["score"]==sum(s["votes"].get(path,0) for s in got["sources"]
                                                     if s["group"]<0 or m & (1 << s["group"]))
                        checks += 1
    for args in ({"id":"missing"},{"protected":1,"retained":0},{"mode":"missing"},{"price":"missing"},{"retained":128}):
        try:
            fetch(url+"/api/query?"+urlencode(args))
        except HTTPError as exc:
            assert exc.code==400
        else:
            raise AssertionError(args)
    return checks


def browser(url, capture):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        edge = pw.chromium.launch(channel="msedge",headless=True)
        for locale in ("en","ru"):
            for width,height in ((1240,960),(390,844)):
                def tr(en,ru):
                    return ru if locale=="ru" else en
                page = edge.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
                errors = []
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url+"/?lang="+locale)
                page.get_by_text(tr("A counterexample exists","Найден контрпример"),exact=True).wait_for()
                assert page.locator("html").get_attribute("lang")==locale
                assert page.locator("#ranking tr").count()==3
                page.locator("#worst").click()
                page.get_by_text(tr("Protected 0 · retained 2","Защита 0 · оставлено 2"),exact=True).wait_for()
                assert page.locator("#ranking tr").first.locator("td").last.locator("b").inner_text()=="F2"
                if capture and locale=="en" and width==1240:
                    page.screenshot(path=capture/"leader-en.png",animations="disabled")
                page.locator("#apply").click()
                page.get_by_text(tr("Guaranteed","Гарантия подтверждена"),exact=True).wait_for()
                assert page.locator('[data-group="0"][data-key="retained"]').is_disabled()
                page.locator('[data-group="1"][data-key="retained"]').check()
                page.get_by_text(tr("Protected 1 · retained 3","Защита 1 · оставлено 3"),exact=True).wait_for()
                page.select_option("#price","groups")
                page.get_by_text(tr("1 group · G0","1 группа · G0"),exact=True).wait_for()
                page.locator("#list-scene").click()
                page.get_by_text(tr("4 mentions · G0, G1","4 упоминания · G0, G1"),exact=True).wait_for()
                assert page.locator("#mode").input_value()=="set"
                page.select_option("#mode","ordered")
                page.get_by_text(tr("31 mentions · G0, G1, G2","31 упоминание · G0, G1, G2"),exact=True).wait_for()
                assert page.locator("#verdict").inner_text()==tr("A counterexample exists","Найден контрпример")
                assert page.locator("#ranking tr").nth(1).locator("td").last.locator("b").inner_text()=="F3"
                assert "30 > 29" in page.locator("#tie-info").inner_text()
                if capture and locale=="en" and width==1240:
                    page.screenshot(path=capture/"shortlist-en.png",animations="disabled")
                page.locator('[data-group="2"][data-key="retained"]').check()
                page.get_by_text(tr("Protected 3 · retained 7","Защита 3 · оставлено 7"),exact=True).wait_for()
                assert page.locator("#world-outcome").inner_text()==tr("Answer matches","Ответ совпал")
                assert page.locator("#worst").is_enabled()
                page.locator("#worst").click()
                page.get_by_text(tr("Protected 3 · retained 3","Защита 3 · оставлено 3"),exact=True).wait_for()
                page.locator("#apply").click()
                page.get_by_text(tr("Protected 7 · retained 7","Защита 7 · оставлено 7"),exact=True).wait_for()
                assert page.locator("#worst").is_disabled()
                page.locator('[data-group="2"][data-key="protected"]').uncheck()
                page.get_by_text(tr("Protected 3 · retained 7","Защита 3 · оставлено 7"),exact=True).wait_for()
                page.locator("#worlds button[data-mask='3']").click()
                page.get_by_text(tr("Protected 3 · retained 3","Защита 3 · оставлено 3"),exact=True).wait_for()
                page.locator("#language").click()
                page.get_by_text(tr("Защита 3 · оставлено 3","Protected 3 · retained 3"),exact=True).wait_for()
                assert page.locator("#mode").input_value()=="ordered" and page.locator("#price").input_value()=="mentions"
                page.locator("summary").click()
                assert "340968470942131" in page.locator("#raw-files").inner_text()
                assert page.locator("#graph path").count()>0 and page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors,errors
                page.close()
        edge.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--browser",action="store_true")
    cli.add_argument("--capture",type=Path,help="save both English screenshots to this directory")
    args=cli.parse_args()
    with subprocess.Popen([sys.executable,"-B",str(HERE/"serve.py"),"--port","0"],stdout=subprocess.PIPE,text=True) as child:
        try:
            url=child.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            total=verify_http(url)
            if args.browser or args.capture:
                if args.capture:
                    args.capture.mkdir(parents=True,exist_ok=True)
                browser(url,args.capture)
            print(total,"HTTP states, 3 contracts and 2 objectives in both source windows. EN/RU browser:",bool(args.browser or args.capture))
        finally:
            child.terminate()
