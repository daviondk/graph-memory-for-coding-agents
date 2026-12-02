"""Exercise the actual browser and verify rendered receipts at desktop and mobile widths."""
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright
from engine import HERE, menu, world
from serve import Handler


def check_page(page,params):
    data=world(params["session"],params["step"],params["budget"],params["method"],params["predicate"],params["codec"])
    page.wait_for_function("arg=>document.body.dataset.ready==='true' && document.querySelector('#request').textContent===arg",
                           arg=data["request"] or "No packet")
    assert page.locator("#comparison tr").nth(0).locator("td").nth(6).inner_text()==str(data["used"])+" B"
    assert page.locator("#answer .source").count()==len(data["answer"])
    for i,(k,row) in enumerate(data["answer"]):
        source=page.locator("#answer .source").nth(i)
        assert source.locator("strong").inner_text()=="S"+str(k)
        assert source.locator(".token").all_inner_texts()==[data["labels"][str(f)] for f in row]
    assert page.locator("#statement").text_content()=="\n".join(data["sql"])
    assert page.locator("#response").text_content()==(data["response"] or "No packet")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    return data


def visit(base, channel, preview):
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=channel,headless=True)
        try:
            for w,h in ((1190,950),(390,844)):
                page=browser.new_page(viewport={"width":w,"height":h},device_scale_factor=1)
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.goto(base,wait_until="networkidle")
                assert page.locator("#session option").count()==99
                check_page(page,scenes["filter"])
                for key in ("eviction","context","filter"):
                    page.locator("[data-scene="+key+"]").click()
                    page.wait_for_function("document.body.dataset.ready==='true'")
                    check_page(page,scenes[key])
                    if key=="context" and w>1000 and preview:
                        page.locator("#sizesbox summary").click()
                        page.screenshot(path=str(preview),full_page=True,animations="disabled")
                changes=dict(scenes["filter"])
                for select,val in (("budget","128"),("method","PlusBoth"),("predicate","Global"),("codec","Standard")):
                    page.locator("#"+select).select_option(val)
                    changes[select]=int(val) if select=="budget" else val
                    page.wait_for_function("document.body.dataset.ready==='true'")
                    check_page(page,changes)
                changes.update(session=menu()[1]["id"],step=None)
                page.locator("#session").select_option(changes["session"])
                page.wait_for_function("document.body.dataset.ready==='true'")
                item=check_page(page,changes)
                changes["step"]=item["steps"][-1]
                page.locator("#step").select_option(str(changes["step"]))
                page.wait_for_function("document.body.dataset.ready==='true'")
                check_page(page,changes)
                page.goto(base+"?"+urlencode(scenes["context"])+"&contrast=control",wait_until="networkidle")
                check_page(page,scenes["context"])
                assert not errors,errors
                page.close()
        finally:
            browser.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--channel",default="msedge")
    cli.add_argument("--preview",type=Path)
    args=cli.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        th=Thread(target=server.serve_forever,daemon=True)
        th.start()
        try:
            visit(f"http://127.0.0.1:{server.server_port}/",args.channel,args.preview)
        finally:
            server.shutdown()
            th.join()
    print("All guided cases and interactive controls passed at desktop and mobile widths.")
