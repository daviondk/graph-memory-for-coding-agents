"""Exercise the local exhibit and capture its registered gained/lost examples."""
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright
from engine import HERE, corpus, view
from serve import Handler


def ready(page):
    page.wait_for_function("document.body.dataset.ready === 'true'")


def open_scene(page, origin, scene):
    page.goto(origin+"/?"+urlencode({"session":scene["session"],"step":scene["step"]}))
    page.wait_for_function("([sid,n])=>document.body.dataset.ready==='true' && document.querySelector('#session').value===sid && +document.querySelector('#step').value===n",
                           arg=[scene["session"],scene["step"]])
    # Deep links may run one intermediate rendering before the requested one is ready.
    page.wait_for_function("tick=>document.querySelector('#state').textContent.startsWith('Event '+tick+' ·')",
                           arg=scene["event"])


def verify_scene(page, scene, method):
    expected = view(scene["session"],scene["step"]-1,method)
    page.wait_for_function("txt=>document.querySelector('#sql').textContent.endsWith(txt)",
                           arg=("score DESC, sr" if method=="Flat" else "sr")+" LIMIT 5\n")
    ready(page)
    assert page.locator("#rows button").all_inner_texts()==["F"+str(r["file"]) for r in expected["recommendation"]]
    assert page.locator("#latest span").all_inner_texts()==["F"+str(f) for f in expected["latest"]]
    assert page.locator("#outcome").is_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("#reveal").click()
    page.wait_for_selector("#outcome:not([hidden])")
    assert page.locator("#outcome strong").inner_text()=="Observed file F"+str(scene["actual"])
    rank=scene[method]
    assert (f"rank {rank}." if rank else "Outside the five") in page.locator("#outcome").inner_text()
    if rank:
        page.locator("#rows button").nth(rank-1).click()
        assert page.locator("#filetitle").inner_text()=="Evidence for F"+str(scene["actual"])


def run(preview=None):
    scenes=json.loads((HERE/"audit.json").read_bytes())["examples"]
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        worker=Thread(target=server.serve_forever,daemon=True)
        worker.start()
        origin=f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel="msedge",headless=True)
                try:
                    for w,h in ((1400,950),(390,844)):
                        page=browser.new_page(viewport={"width":w,"height":h},device_scale_factor=1)
                        errors=[]
                        page.on("pageerror",lambda e: errors.append(str(e)))
                        for name,scene in scenes.items():
                            open_scene(page,origin,scene)
                            for method in ("Flat","Search"):
                                page.locator("#method").select_option(method)
                                verify_scene(page,scene,method)
                                if preview and name=="gained" and method=="Flat" and w>1000:
                                    page.screenshot(path=str(preview))
                        # Empty traces are available in the same selector as scored traces.
                        empty=next((sid for sid,s in corpus()["sessions"].items() if not s["search"]),None)
                        if empty:
                            s=corpus()["sessions"][empty]
                            page.locator("#panel").select_option(s["panel"])
                            page.locator("#session").select_option(empty)
                            page.wait_for_selector("#status:text('No qualifying search')")
                            assert page.locator("#data").is_hidden()
                        assert not errors,errors
                        page.close()
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()
    print("Verified gained and lost file predictions, both ranking modes and desktop/mobile rendering")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--preview",type=Path)
    run(cli.parse_args().preview)
