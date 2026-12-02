"""Exercise the local HTTP interface and interactive controls at desktop and mobile sizes."""
import argparse
import threading
from urllib.error import HTTPError
from urllib.request import urlopen
from serve import HERE, server

def require(test):
    if not test:
        raise ValueError("exhibit behavior changed")

def run(browser,capture):
    with server(0) as http:
        http.RequestHandlerClass.log_message=lambda *args:None
        thread=threading.Thread(target=http.serve_forever,daemon=True)
        thread.start()
        url=f"http://127.0.0.1:{http.server_port}/"
        try:
            for b in range(9):
                for i in range(8):
                    with urlopen(url+f"?b={b}&i={i}") as resp:
                        html=resp.read().decode()
                    require(html.count(f"<b>{int(i>=b)} archive SELECT</b>")==2)
                    require("Restore old source" in html and "Keep old source released" in html)
            for panel in ("3","4"):
                with urlopen(url+"?view=trace&panel="+panel) as resp:
                    text=resp.read().decode()
                require("online</b>" in text and "with hindsight</b>" in text)
            for path in ("?i=9","?b=-1","?view=unknown","?view=trace&panel=1"):
                try:
                    urlopen(url+path)
                except HTTPError as exc:
                    require(exc.code==400)
                else:
                    require(False)
            if browser:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    edge=pw.chromium.launch(channel="msedge",headless=True)
                    for width,height in ((1040,740),(390,844)):
                        page=edge.new_page(viewport=dict(width=width,height=height))
                        page.goto(url)
                        require(page.get_by_text("1 archive SELECT",exact=True).count()==2)
                        if capture and width>500:
                            page.locator("main").screenshot(path=HERE/"decision.png")
                        page.locator("select[name=b]").select_option("5")
                        page.get_by_role("button",name="Run both decisions").click()
                        require(page.get_by_text("0 archive SELECT",exact=True).count()==2)
                        page.locator("summary").first.click()
                        page.get_by_role("link",name="Recorded session").click()
                        page.locator("select[name=panel]").select_option("4")
                        page.get_by_role("button",name="Show session").click()
                        require("with hindsight" in page.locator("main").inner_text())
                        require(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
                        page.close()
                    edge.close()
            print("Checked 72 budget/probe combinations, two real sessions, invalid inputs and browser =",browser)
        finally:
            http.shutdown()
            thread.join()

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser",action="store_true")
    cli.add_argument("--capture",action="store_true")
    args=cli.parse_args()
    run(args.browser or args.capture,args.capture)
