"""Capture the two working SQLite views and verify every encoded scene against a new replay."""
import importlib.util
import os
from pathlib import Path
import sys
from threading import Thread
from http.server import ThreadingHTTPServer

from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND/"explain"))
from explain_app import archive,handler
source=ROUND.parent/"graph_memory_round68/walkthrough/record_demo.py"
spec=importlib.util.spec_from_file_location("r68_reviewed_media",source)
pipeline=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


def capture(tmp):
    states,frames={},{}
    errors,requests=[],[]
    with archive(None) as p:
        class Quiet(handler(p)):
            def log_message(self,*_):pass
        with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http:
            thread=Thread(target=http.serve_forever,daemon=True);thread.start()
            base=f"http://127.0.0.1:{http.server_port}"
            try:
                with sync_playwright() as pw:
                    exe=next((str(x) for x in (Path(os.environ.get("PROGRAMFILES(X86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe",
                                Path(os.environ.get("PROGRAMFILES","C:/Program Files"))/"Google/Chrome/Application/chrome.exe") if x.exists()),None)
                    browser=pw.chromium.launch(headless=True,executable_path=exe,env={**os.environ,"TEMP":str(tmp),"TMP":str(tmp)},
                        args=["--disable-background-networking","--disk-cache-size=1048576","--disable-gpu-shader-disk-cache"])
                    try:
                        page=browser.new_context(viewport=dict(width=pipeline.media.WIDTH,height=pipeline.media.HEIGHT),
                                                 reduced_motion="reduce").new_page()
                        page.add_init_script("("+pipeline.POINTER+")()")
                        page.on("pageerror",lambda e:errors.append(str(e)))
                        page.on("request",lambda req:requests.append(req.url))
                        def snap(key,selector,y,visible,fields,before=False):
                            focus=page.locator(selector).first
                            focus.evaluate("(e,y)=>scrollBy(0,e.getBoundingClientRect().top-y)",y)
                            box=focus.bounding_box()
                            page.mouse.move(box["x"]+8,box["y"]+8,steps=6)
                            for sel in visible:
                                b=page.locator(sel).first.bounding_box()
                                assert b and -.5<=b["y"] and b["y"]+b["height"]<=pipeline.media.HEIGHT+0.5,(key,sel,b)
                            f=key+("-before.png" if before else "-after.png")
                            page.screenshot(path=tmp/f,animations="disabled")
                            if before:
                                return f
                            frames[key]=[f]
                            states[key]={ident:page.locator("#"+ident).inner_text() for ident in fields}
                            return states[key]
                        page.goto(base,wait_until="networkidle")
                        page.get_by_role("button",name="An independent withdrawal").click()
                        page.wait_for_function("document.querySelector('#now').textContent==='3'")
                        page.get_by_role("button",name="A grouped withdrawal").click()
                        page.wait_for_function("document.querySelector('#now').textContent==='4'")
                        rec=snap("catalog","#catalog",55,["#catalog","#now","#witness"],["catalog","now","full","worlds"])
                        assert rec["catalog"].startswith("308 recorded sessions") and rec["now"]=="4"
                        shot=snap("grouped","#witness",244,["#witness"],[],True)
                        page.locator("#witness").click()
                        page.wait_for_function("document.querySelector('#now').textContent==='2'")
                        rec=snap("grouped","#witness",220,["#now","#rankings tr:first-child","#mask"],["now","mask","rankings"])
                        assert rec["mask"]=="Mask 11 of 15" and "13/36" in rec["rankings"]
                        if "--verify" not in sys.argv:frames["grouped"]=[shot]*6+frames["grouped"]
                        page.goto(base+"/explain",wait_until="networkidle")
                        page.wait_for_function("document.body.dataset.world==='32767'")
                        rec=snap("closest","#world-count",87,["#rank","#world-count","#distance","#arbitrary"],
                                 ["source","world-count","distance","arbitrary","rank"])
                        assert "F40 (archived ID 40)" in rec["source"] and rec["world-count"]=="7,104 / 32,768" and "10 groups" in rec["arbitrary"]
                        rec=snap("locks","#lock-count",526,["#rank","#lock-count","#lock-list","#greedy"],
                                 ["lock-count","lock-list","greedy"])
                        assert rec["lock-count"]=="Hold 4 groups" and rec["lock-list"].splitlines()==["E4 ON","E5 ON","E10 ON","E11 ON"] and "14 groups" in rec["greedy"]
                        shot=snap("replay","#replay",317,["#replay"],[],True)
                        page.locator("#replay").click()
                        page.wait_for_function("document.body.dataset.world==='31743'")
                        rec=snap("replay","#rank",73,["#rank","#distance","#groups input:nth-child(1)"],["rank","distance","lock-count","world-count"])
                        assert rec["rank"]=="#2" and not page.get_by_label("E11",exact=True).is_checked()
                        assert page.locator("#groups input:not(:checked)").count()==1
                        if "--verify" not in sys.argv:frames["replay"]=[shot]*6+frames["replay"]
                        assert not errors and all(uri.startswith(base+"/") for uri in requests)
                    finally:
                        browser.close()
            finally:
                http.shutdown();thread.join()
    return dict(rendered_frames=frames,focus_bounds={}),states


if __name__=="__main__":
    pipeline.HERE,pipeline.HTML,pipeline.capture=HERE,ROUND/"explain/index.html",capture
    pipeline.main()
