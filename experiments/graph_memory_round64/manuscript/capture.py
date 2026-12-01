"""Capture the public demo controls in their real, reversible Playwright case using local Chromium."""
from contextlib import closing
from http.server import ThreadingHTTPServer
import importlib.util
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
MAIN=HERE.parent/"demo"/"serve.py"
spec=importlib.util.spec_from_file_location("evidence_ui",MAIN)
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)


def capture():
    with ThreadingHTTPServer(("127.0.0.1",0),app.Server) as server:
        worker=Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(channel="msedge",headless=True)
                page=browser.new_page(viewport={"width":1000,"height":920},device_scale_factor=1.5)
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.wait_for_function("document.querySelectorAll('#rank tr').length === 20")
                assert page.locator("#query").input_value()=="405caf34d52dc85b3655ad2f"
                page.locator("#gold").check()
                page.wait_for_function("document.querySelector('#rank tr.gold') !== null")
                box=page.locator(".layout").bounding_box()
                height=page.locator("#rank tr").nth(4).bounding_box()
                bottom=height["y"]+height["height"]+4
                page.screenshot(path=str(HERE/"viewer.png"),clip=dict(x=box["x"],y=box["y"],width=box["width"],height=bottom-box["y"]))
                browser.close()
        finally:
            server.shutdown();worker.join()


if __name__=="__main__":
    capture()
