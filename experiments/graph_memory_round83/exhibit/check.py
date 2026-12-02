"""Verify the SQLite decoder, archive fixture and browser controls."""
import argparse
from io import BytesIO
import json
import sys
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

from engine import HERE, PLANS, SOURCE, execute, mapped
from serve import server

EXPECTED = {"retained": ([1, 7, 33], [17, 18, 49], True),
            "omitted": ([1, 0, 33], [17, 18, 49], True),
            "miss": ([0, 0, 0], [16, 18, 16], False)}
ORDER = ["F8", "F13", "F32", "F29", "F19"]


def oracle_blob(values):
    accumulator = 0
    for value in values:
        accumulator = (accumulator << 52) + value
    bits = 52 * len(values)
    padding = (-bits) % 8
    return (accumulator << padding).to_bytes((bits + padding) // 8, "big")


def fixture():
    sys.path.insert(0, str(HERE.parent / "provenance"))
    from cursor_reads import sessions
    matches = [(task, project, records[SOURCE["source"]]) for sid, task, project, records
               in sessions("CursorRead1") if sid == SOURCE["session"]]
    assert len(matches) == 1
    task, project, record = matches[0]
    assert [task, project] == [SOURCE["task"], SOURCE["project"]]
    assert list(record.paths) == SOURCE["paths"] and list(map(list, record.queries)) == SOURCE["reads"]
    training = json.loads((HERE.parent / "codec" / "training.json").read_text(encoding="utf-8"))
    assert training["omitted"]["5"] == 0 and project not in training["projects"]
    # Compare independently executed SQL with the registered study implementation.
    sys.path.insert(0, str(HERE.parent / "codec"))
    from sqlcodec import Session
    files = [mapped(p) for p in record.paths]
    for plan in PLANS:
        db = Session()
        try:
            db.write(SOURCE["source"], files, plan, 0)
            for _, address in record.queries:
                query = mapped(address)
                ours = execute(plan, query)
                words, op, status, size = db.read(SOURCE["source"], query, plan, 0)
                assert [f"{w:013x}" for w in words] == ours["answer"]
                assert (op, status, size) == (ours["operation"], int(ours["row"]), ours["payload_bytes"])
                stats = db.stats()
                for study_key, exhibit_key in (("postings", "posting_count"), ("ordinal_bytes", "ordinal_bytes"),
                        ("archive_bytes", "archive_bytes"), ("client_bytes", "client_bytes"),
                        ("page_bytes", "page_bytes"), ("empty_page_bytes", "empty_schema_bytes")):
                    assert stats[study_key] == ours[exhibit_key]
        finally:
            db.close()


def exhaustive_source():
    values = list(map(mapped, SOURCE["paths"]))
    expected_hex = [f"{value:013x}" for value in values]
    # Include near misses with the first six bytes equal to the omitted word.
    cases = sorted({*values, 0, (1 << 52) - 1, mapped(33), *(values[0] ^ bit for bit in (1, 2, 4, 8))})
    for query in cases:
        actual = [execute(plan, query) for plan in PLANS]
        member = query in values
        assert all(r["answer"] == (expected_hex if member else []) for r in actual)
        assert all(r["row"] is member for r in actual)
        assert actual[2]["payload_hex"] == (oracle_blob(values).hex() if member else None)
        assert actual[0]["payload_hex"] == (f"{values.index(query):02x}" if member else None)
        literal = actual[1]["payload_hex"]
        if query in values[1:]:
            assert literal == oracle_blob(values)[:7].hex()
        else:
            assert literal == ("" if member else None)
        assert [r["posting_count"] for r in actual] == [5, 0, 5]
        assert [r["ordinal_bytes"] for r in actual] == [5, 0, 0]
        assert [r["client_bytes"] for r in actual] == [26, 26, 0]
        assert [r["key_model"] for r in actual] == [75, 0, 75]
        assert all(r["archive_bytes"] == 33 and r["page_bytes"] >= r["empty_schema_bytes"] > 0
                   for r in actual)
    return len(cases)


def http_checks(base):
    for key, (payload, roundtrip, hit) in EXPECTED.items():
        with urlopen(f"{base}/api?case={key}") as response:
            state = json.load(response)
        assert state["selected"] == key and state["step"] == SOURCE["selected"][key]
        plans = state["plans"]
        assert [row["payload_bytes"] for row in plans] == payload
        assert [row["roundtrip_model"] for row in plans] == roundtrip
        assert [row["response_with_status"] for row in plans] == [v + 1 for v in payload]
        assert all(row["caller_bytes"] == (33 if hit else 0) for row in plans)
        assert all(row["row"] is hit for row in plans)
    for path, code in (("/?case=unseen", 400), ("/api?case=omitted&case=miss", 400),
                       ("/api?query=2", 400), ("/unknown", 404)):
        try:
            urlopen(base + path)
        except HTTPError as err:
            assert err.code == code
        else:
            raise AssertionError(path)


def browser_checks(base, capture, channel):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel or None, headless=True)
        for width, height in ((1240, 960), (390, 844)):
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            page.goto(base)
            for key, (payload, _, hit) in EXPECTED.items():
                page.locator(f'[data-choice="{key}"]').click()
                assert page.locator(f'[data-case="{key}"]').count() == 1
                assert page.locator(f'[data-choice="{key}"]').get_attribute("aria-current") == "true"
                assert page.locator("#answer").inner_text() == (" → ".join(ORDER) if hit else "Empty list []")
                for plan, size in zip(PLANS, payload):
                    cells = page.locator(f'tr[data-plan="{plan}"] td').all_inner_texts()
                    assert cells[:2] == [("1 row" if hit else "no row"), str(size)]
                if key == "omitted" and capture and width == 1240:
                    from PIL import Image
                    img = Image.open(BytesIO(page.screenshot()))
                    img.save(capture, format="WEBP", quality=86, method=5)
                page.locator("#queries > summary").click()
                shown = page.locator(".payload").all_inner_texts()
                if key == "omitted":
                    assert shown[0] == "X'00'" and shown[1] == "X''"
                elif not hit:
                    assert shown == ["—"] * 3
                else:
                    assert shown[0] == "X'02'" and shown[1] == "X'15fb38547ff692'"
                for detail in ("storage", "proof", "history"):
                    page.locator("#" + detail + " > summary").click()
                    assert page.locator("#" + detail).get_attribute("open") is not None
                assert page.locator("[data-store=xor] td").all_inner_texts()[:5] == ["26", "33", "5", "75", "5"]
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors, errors
            page.close()
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", action="store_true", help="verify source and Reads against the frozen archive")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--channel", default="msedge", help="Playwright browser channel; empty for bundled Chromium")
    parser.add_argument("--capture", help="also save the desktop omitted-address screenshot as WebP")
    args = parser.parse_args()
    if not __debug__:
        parser.error("checks require Python without -O")
    if args.archive:
        fixture()
    count = exhaustive_source()
    with server(0) as http:
        http.RequestHandlerClass.log_message = lambda *args: None
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{http.server_port}"
            http_checks(base)
            if args.browser or args.capture:
                browser_checks(base, args.capture, args.channel)
        finally:
            http.shutdown()
            thread.join()
    print(f"Checked {count} file probes x 3 SQL plans, 3 HTTP scenarios; "
          f"archive={args.archive}, desktop and mobile browsers={bool(args.browser or args.capture)}")


if __name__ == "__main__":
    main()
