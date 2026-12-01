"""Optional browser test. Requires Playwright plus Edge or a Playwright Chromium installation."""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright
from verify import HERE, service


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("msedge","chrome","chromium"), default="msedge")
    parser.add_argument("--screenshots",type=Path)
    opts = parser.parse_args()
    with service(HERE) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=opts.channel,headless=True)
        for label,width,height in (("desktop",1280,920),("mobile",390,844)):
            page = browser.new_page(viewport={"width":width,"height":height})
            errors = []
            requests = []
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("request",lambda r: requests.append(r.url))
            page.goto(url)
            page.wait_for_function("() => document.querySelectorAll('#rankings tr').length === 8")
            assert "53 B" in page.locator("#costs tr").first.inner_text()
            assert "24 B" in page.locator("#costs tr").first.inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if opts.screenshots:
                opts.screenshots.mkdir(exist_ok=True,parents=True)
                page.screenshot(path=str(opts.screenshots/f"graph-demo-{label}.png"),full_page=True)
            states=0
            for key,repo in (("w3lib","scrapy/w3lib"),("hpack","python-hyper/hpack"),("atomicwrites","untitaker/python-atomicwrites")):
                page.select_option("#case",key)
                page.wait_for_function("(repo) => document.querySelector('#commit').textContent.startsWith(repo+'@')",arg=repo)
                for k in range(9):
                    page.locator("#advance").fill(str(k))
                    page.wait_for_function("(n) => document.querySelectorAll('#history summary.modeled').length === n",arg=k)
                    assert page.locator("#history .event").count()==8
                    for method in ("count","half"):
                        page.select_option("#method",method)
                        assert "Both SQLite representations agree" in page.locator("#status").inner_text()
                        expected = "Score counts" if method=="count" else "Exact scores"
                        assert expected in page.locator("#scoreDetail").inner_text()
                        assert page.locator("#naive tr").count()==page.locator("#rankings tr").count()
                        states += 1
                assert page.locator("#payload").text_content()=="(empty)"
                assert all(x=="0" for x in page.locator("#rankings tr td:nth-child(3)").all_text_contents())
            page.locator("#naiveLabel").click()
            assert page.locator("#naive").is_visible()
            page.locator("#history summary").first.click()
            assert page.locator("#history li").first.is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors,errors
            assert all(u.startswith(url) for u in requests),requests
            print(f"PASS {label}: {states} UI choices, local HTTP only, no horizontal viewport overflow.")
            page.close()
        browser.close()


if __name__=="__main__":
    main()
