"""Verify the live HTTP application and optionally exercise desktop and mobile browsers."""
import argparse
from collections import defaultdict
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from serve import DEFAULT, EXP, HERE, PHASE, PHASE_RIVAL, ROUND, phase_input, read


def fetch(url):
    with urlopen(url, timeout=15) as result:
        return result.read()


def rational(w, dropped):
    events = w["events"]
    active = w["fixed"]
    for j, bits in enumerate(w["groups"]):
        if not dropped & (1 << j):
            active |= bits
    score = defaultdict(Fraction)
    last = {}
    for i, (den, row) in enumerate(events):
        if not active & (1 << i):
            continue
        for pos, p in enumerate(row):
            score[p] += Fraction(1, den)
            last[p] = (i, -pos)
    return [(p, score[p]) for p in sorted(score, key=lambda p: (score[p], last[p]), reverse=True)]


def http(url):
    assert "Когда конкурент".encode() in fetch(url)
    for topic in ("margin", "planner", "previous"):
        assert fetch(url + "/notes/" + topic).decode().startswith("# ")
    catalog = json.loads(fetch(url + "/api/catalog"))
    assert catalog["default"] == DEFAULT and catalog["rival"] == 6 and len(catalog["windows"]) == 81
    roster = {"short-" + w["key"]: w for w in read(EXP / "graph_memory_round75/transfer/roster.json.gz")}
    roster[PHASE] = phase_input()
    checks = tested_rivals = worlds = 0
    for item in catalog["windows"]:
        uid = item["id"]
        w = roster[uid]
        full = rational(w, 0)
        leader = full[0][0]
        expected = {p: None for p, _ in full[1:]}
        priced = dict(expected)
        cheapest_at_min = dict(expected)
        prices = [sum(len(paths) for i, (_, paths) in enumerate(w["events"]) if bits & (1 << i)) for bits in w["groups"]]
        def price(mask):
            return sum(c for j,c in enumerate(prices) if mask & (1 << j))
        all_ranks = {}
        for mask in sorted(range(1 << item["groups"]), key=lambda m: (m.bit_count(), m)):
            ids = all_ranks[mask] = rational(w, mask)
            for p, score in ids:
                if p == leader:
                    break
                if expected[p] is None:
                    expected[p] = mask.bit_count()
                if mask.bit_count() == expected[p]:
                    cheapest_at_min[p] = price(mask) if cheapest_at_min[p] is None else min(cheapest_at_min[p], price(mask))
                priced[p] = price(mask) if priced[p] is None else min(priced[p], price(mask))
        worlds += len(all_ranks)
        default_result = json.loads(fetch(url + "/api/world?" + urlencode({"id": uid})))
        assert {r["file"]: r["minimum"] for r in default_result["rivals"]} == expected
        assert default_result["verified_worlds"] == len(all_ranks)
        cost_result = json.loads(fetch(url + "/api/world?" + urlencode({"id": uid, "objective":"mentions"})))
        assert {r["file"]: r["minimum"] for r in cost_result["rivals"]} == priced
        tested_rivals += len(expected)
        targets = {default_result["rival"]}
        for reachable in (True, False):
            choice = next((p for p, v in expected.items() if (v is not None) == reachable), None)
            if choice is not None:
                targets.add(choice)
        if uid == DEFAULT:
            targets.add(6)
        if uid == PHASE:
            targets.add(PHASE_RIVAL)
        for rival, (goal, optima) in product(sorted(targets), (("groups", expected), ("mentions", priced))):
            reply = json.loads(fetch(url + "/api/world?" + urlencode({"id":uid, "rival":rival, "objective":goal})))
            witness = reply["witness"]
            if witness is not None:
                objective_value = witness.bit_count() if goal == "groups" else price(witness)
                assert objective_value == optima[rival]
            assert reply["min_price_at_min_count"] == cheapest_at_min[rival]
            masks = {0, (1 << item["groups"]) - 1}
            if witness is not None:
                masks.add(witness)
            if uid == DEFAULT and rival == 6:
                masks.update((2, 4))
            for mask in masks:
                query = urlencode({"id": uid, "rival": rival, "mask": mask, "objective":goal})
                current = json.loads(fetch(url + "/api/world?" + query))
                assert current["witness"] == witness and current["minimum"] == optima[rival]
                assert current["current_price"] == price(mask)
                for name, gold in (("after", all_ranks[mask]), ("before", all_ranks[0])):
                    actual = [(r["file"], Fraction(r["score"], current["scale"])) for r in current[name]]
                    assert gold == actual and [r["rank"] for r in current[name]] == list(range(1, len(gold)+1))
                score = dict(all_ranks[mask])
                for role, p in (("leader", leader), ("rival", rival)):
                    votes = sum(g[role] for g in current["sources"] if g["retained"])
                    assert Fraction(votes, current["scale"]) == score.get(p, 0)
                order = [p for p, _ in all_ranks[mask]]
                assert current["ahead"] == (rival in order and (leader not in order or order.index(rival) < order.index(leader)))
                if mask == witness:
                    assert current["ahead"]
                checks += 1
    for bad in ({"id": "missing"}, {"id": DEFAULT, "rival": 18}, {"id": DEFAULT, "mask": -1},
                {"id": DEFAULT, "mask": 16}, {"id":DEFAULT,"objective":"unknown"}):
        try:
            fetch(url + "/api/world?" + urlencode(bad))
        except HTTPError as error:
            assert error.code == 400
        else:
            raise AssertionError(bad)
    return checks, tested_rivals, worlds


def browser(url, snapshot, phase_snapshot, snapshot_language):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        edge = pw.chromium.launch(channel="msedge", headless=True)
        for language, (width, height) in product(("ru","en"), ((1240, 960), (390, 844))):
            def label(ru, en):
                return en if language == "en" else ru
            page = edge.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + label("", "/?lang=en"))
            page.get_by_text(label("2 группы · G1, G2","2 groups · G1, G2"), exact=True).wait_for()
            assert page.locator("html").get_attribute("lang") == language
            assert page.locator("#graph").get_attribute("aria-label") == label(
                "Граф источников, исходного лидера и выбранного конкурента",
                "Graph linking source groups to the original leader and selected rival")
            assert page.locator("#window option").count() == 81
            assert page.locator("#graph path").count() == 4
            page.locator("#apply").click()
            page.get_by_text(label("F6 обогнал F18","F6 overtook F18"), exact=True).wait_for()
            assert "F32" in page.locator("#top").inner_text() and label("№ 17","Rank 17") in page.locator("#positions").inner_text()
            if snapshot is not None and width > 500 and language == snapshot_language:
                page.screenshot(path=snapshot, animations="disabled")
            page.locator('[data-group="1"]').check()
            page.get_by_text(label("Маска отзыва 4 ·","Withdrawal mask 4 ·"), exact=False).wait_for()
            assert label("уступает","ranks below") in page.locator("#verdict").inner_text()
            page.locator("#reset").click()
            page.get_by_text(label("Маска отзыва 0 ·","Withdrawal mask 0 ·"), exact=False).wait_for()
            page.locator("summary").click()
            assert page.locator("#all-ranks tr").count() == 33
            page.locator("#rival").select_option("1")
            page.wait_for_function("document.querySelector('#raw').href.includes('rival=1&')")
            page.locator("#window").select_option(index=2)
            page.wait_for_function("!document.querySelector('#raw').href.includes('00d2a1c6')")
            page.locator("#example-price").click()
            page.get_by_text(label("1 группа · G1","1 group · G1"), exact=True).wait_for()
            page.locator("#apply").click()
            page.get_by_text(label("Маска отзыва 2 · 20 упоминаний","Withdrawal mask 2 · 20 mentions"), exact=True).wait_for()
            assert label("обогнал","overtook") in page.locator("#verdict").inner_text()
            page.select_option("#objective","mentions")
            page.get_by_text(label("16 упоминаний · G0, G2","16 mentions · G0, G2"), exact=True).wait_for()
            page.locator("#apply").click()
            page.get_by_text(label("Маска отзыва 5 · 16 упоминаний","Withdrawal mask 5 · 16 mentions"), exact=True).wait_for()
            assert label("F2 обогнал F24","F2 overtook F24") == page.locator("#verdict").inner_text()
            if phase_snapshot and width > 500 and language == snapshot_language:
                page.evaluate("window.scrollTo(0,0)")
                page.screenshot(path=phase_snapshot, animations="disabled")
            assert not page.locator("#error").is_visible()
            if language == "en":
                assert page.get_by_role("checkbox", name="Keep G1").is_checked()
                assert "contribution" in page.locator("#graph path title").first.text_content()
                assert "Archive ID" in page.locator("#positions [title]").first.get_attribute("title")
                assert "Русский" in page.locator("#language").inner_text()
                visible = page.locator("main").inner_text()
                assert not any("А" <= ch <= "я" or ch in "Ёё" for ch in visible)
            page.locator("#language").click()
            page.get_by_text(label("F2 overtook F24","F2 обогнал F24"), exact=True).wait_for()
            assert page.locator("html").get_attribute("lang") == label("en","ru")
            assert page.locator("#objective").input_value() == "mentions"
            assert page.locator("#rival").input_value() == str(PHASE_RIVAL)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and not errors
            page.goto(url + "/?lang=" + language + "&mask=-1")
            page.get_by_text(label("Проверьте окно, файл, цель и маску отзыва.",
                                   "Check the window, rival, objective and withdrawal mask."), exact=True).wait_for()
            page.close()
        edge.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true", help="run archive and HTTP checks")
    cli.add_argument("--browser", action="store_true", help="run Microsoft Edge through Playwright")
    cli.add_argument("--snapshot", type=Path, help="optionally save the witness view as PNG")
    cli.add_argument("--phase-snapshot", type=Path, help="optionally save the priced witness view as PNG")
    cli.add_argument("--snapshot-lang", choices=("ru", "en"), default="ru", help="language for optional saved snapshots")
    args = cli.parse_args()
    with subprocess.Popen([sys.executable, "-B", str(HERE / "serve.py"), "--port", "0"],
                          stdout=subprocess.PIPE, text=True) as server:
        try:
            url = server.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            checks, rivals, worlds = http(url)
            show = bool(args.browser or args.snapshot or args.phase_snapshot)
            if show:
                browser(url, args.snapshot, args.phase_snapshot, args.snapshot_lang)
            print(f"{checks} HTTP states; {rivals} rival minima; {worlds} rationally enumerated worlds; "
                  f"RU/EN desktop/mobile browser: {show}.")
        finally:
            server.terminate()
