"""Replay both withdrawal orders on desktop/mobile and compare every row to the frozen oracle."""
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
from urllib.request import urlopen
import sys
from playwright.sync_api import sync_playwright
from serve import HERE, ThreadingHTTPServer, archive, handler


def check(render):
    case=json.loads((HERE.parent/"prior/example.json").read_bytes())
    errors=[]
    with archive(None) as db, tempfile.TemporaryDirectory(dir=HERE) as tmp:
        class Quiet(handler(db)):
            def log_message(self, *_): pass
        with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http, sync_playwright() as pw:
            host=f"http://127.0.0.1:{http.server_port}"
            thread=Thread(target=http.serve_forever,daemon=True);thread.start()
            exe=Path(os.environ.get("PROGRAMFILES(X86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
            try:
                browser=pw.chromium.launch(headless=True,executable_path=str(exe) if exe.exists() else None,
                            env={**os.environ,"TEMP":tmp,"TMP":tmp},args=["--disable-background-networking","--disk-cache-size=1048576"])
                for width in (1140,390):
                    page=browser.new_page(viewport={"width":width,"height":864})
                    guidance_masks=[]
                    def collect(response):
                        from urllib.parse import parse_qs, urlsplit
                        addr=urlsplit(response.url)
                        if addr.path=="/api/guidance":
                            assert response.status==200
                            guidance_masks.append(int(parse_qs(addr.query)["mask"][0]))
                    page.on("response",collect)
                    page.on("pageerror",lambda e: errors.append(str(e)))
                    page.on("request",lambda req:None if req.url.startswith(host+"/") else errors.append(req.url))
                    def verify_mask(mask):
                        page.wait_for_function(f"document.body.dataset.mask==='{mask}'")
                        expected=case["frames"][str(mask)]
                        assert page.locator("#rank").inner_text()==str(expected["target_rank"])
                        assert page.locator("#score").inner_text()=="score 1/5"
                        rows=page.locator("#ranking tr").all()
                        assert [[int(tr.locator("td").nth(1).inner_text()[1:]),tr.locator("td").nth(2).inner_text()] for tr in rows]==expected["ranking"]
                        assert page.locator("#e1").is_checked()==bool(mask&1)
                        assert page.locator("#e2").is_checked()==bool(mask&2)
                        assert page.locator("#hint").inner_text() and not page.locator("#error").inner_text()
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.goto(host+"/case?mask=7");verify_mask(7)
                    assert "E1" in page.locator("#hint").inner_text()
                    page.locator("#e1").uncheck();verify_mask(6)
                    assert "F3 now leads" in page.locator("#hint").inner_text()
                    if render and width==1140:
                        page.screenshot(path=str(HERE/"guided-scene.png"))
                    page.locator("#e2").uncheck();verify_mask(4)
                    assert page.locator("#replay").is_disabled()
                    page.go_back();verify_mask(6)
                    page.locator("#reset").click();verify_mask(7)
                    page.locator("#e2").uncheck();verify_mask(5)
                    page.reload();verify_mask(5)
                    page.locator("#replay").click();verify_mask(4)
                    assert set(guidance_masks)=={4,5,6,7}
                    assert json.load(urlopen(host+case["replay_path"]))["rank"]==2
                    page.locator('a[href="/explain"]').click();page.wait_for_selector("#rank")
                    page.close()
                browser.close()
            finally:
                http.shutdown();thread.join()
    assert not errors,errors
    return {"masks":[7,6,4,5],"ranks":[8,6,2,4],"own_score":"1/5","widths":[1140,390],"case_link_reload":True,
            "browser_back":True,"rankings_checked_per_viewport":8,"foreign_requests_and_js_errors":len(errors)}


if __name__=="__main__":
    verify="--verify" in sys.argv
    result=check("--render" in sys.argv and not verify)
    file=HERE/"verification.json"
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if verify: assert file.read_bytes()==data
    else: file.write_bytes(data)
    print(result)
