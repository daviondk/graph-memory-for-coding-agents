"""Capture the two real SQLite state changes, narrate and verify the encoded walkthrough."""
from contextlib import contextmanager
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from threading import Thread
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
EXHIBIT=HERE.parent
sys.path.insert(0,str(EXHIBIT))
from serve import ThreadingHTTPServer,archive,handler

src=HERE.parents[2]/"graph_memory_round68/walkthrough/record_demo.py"
spec=importlib.util.spec_from_file_location("verified_video_pipeline",src)
pipeline=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)

@contextmanager
def local_archive():
    base="http://127.0.0.1:8775"
    try:
        with urlopen(base+"/case?mask=7",timeout=1.5) as response:
            assert response.read()==(EXHIBIT/"case.html").read_bytes()
        with urlopen(base+"/api/guidance?sid=3&stop=3&mode=independent&file=8&mask=7&k=2",timeout=1.5) as response:
            assert json.load(response)["rank"]==8
    except OSError:
        with archive(None) as db:
            class Quiet(handler(db)):
                def log_message(self,*args):pass
            with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http:
                thread=Thread(target=http.serve_forever,daemon=True);thread.start()
                try: yield f"http://127.0.0.1:{http.server_port}"
                finally: http.shutdown();thread.join()
    else:
        yield base

def capture(tmp):
    oracle=json.loads((EXHIBIT.parent/"prior/example.json").read_bytes())["frames"]
    frames={};states={};errors=[]
    with local_archive() as host,sync_playwright() as pw:
        exe=Path(os.environ.get("PROGRAMFILES(X86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
        with pw.chromium.launch(headless=True,executable_path=str(exe) if exe.exists() else None,
                    env={**os.environ,"TEMP":str(tmp),"TMP":str(tmp)},args=["--disable-background-networking","--disk-cache-size=1048576"]) as browser:
            page=browser.new_page(viewport={"width":pipeline.media.WIDTH,"height":pipeline.media.HEIGHT},reduced_motion="reduce")
            page.add_init_script("("+pipeline.POINTER+")()")
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("request",lambda req:None if req.url.startswith(host+"/") else errors.append(req.url))
            page.goto(host+"/case?mask=7",wait_until="networkidle")
            def move(selector):
                box=page.locator(selector).first.bounding_box()
                assert box
                x=box["x"]+min(12,box["width"]*.5)
                y=box["y"]+box["height"]*.5
                if selector=="#rank":
                    x=box["x"]+box["width"]*.5
                    y=box["y"]-9
                elif "td:nth-child" in selector:
                    x=box["x"]+box["width"]*.65
                page.mouse.move(x,y,steps=6)
            def capture_png(key):
                path=key+".png"
                page.screenshot(path=str(tmp/path),animations="disabled")
                return path
            def snapshot(key,mask,selector,before=None):
                page.wait_for_function(f"document.body.dataset.mask==='{mask}'")
                move(selector)
                expected=oracle[str(mask)]
                rows=page.locator("#ranking tr").evaluate_all("(nodes)=>nodes.map(r=>[Number(r.cells[1].innerText.slice(1)),r.cells[2].innerText])")
                rank=int(page.locator("#rank").inner_text())
                assert rows==expected["ranking"] and rank==expected["target_rank"]
                assert page.locator("#score").inner_text()=="score 1/5" and not page.locator("#error").inner_text()
                for s in ("#rank","#score","#e1","#e2","#ranking tr.target"):
                    b=page.locator(s).bounding_box()
                    assert b and b["y"]>=0 and b["y"]+b["height"]<=pipeline.media.HEIGHT,(key,s,b)
                states[key]=dict(mask=mask,rank=rank,score="1/5",leaders=rows[:2],hint=page.locator("#hint").inner_text())
                last=capture_png(key)
                frames[key]=([before]*4 if before and "--verify" not in sys.argv else [])+[last]
            page.wait_for_function("document.body.dataset.mask==='7'")
            # Keep the entire selected target row visible while retaining the two live controls.
            page.evaluate("window.scrollBy(0,Math.max(0,document.querySelector('#ranking tr.target').getBoundingClientRect().bottom-innerHeight+18))")
            snapshot("start",7,"#rank")
            move("#e1"); before=capture_png("before-first")
            page.locator("#e1").uncheck();snapshot("first",6,"#ranking tr:first-child td:nth-child(2)",before)
            snapshot("source",6,"#p2")
            assert "F3" in page.locator("#p2").inner_text() and "F3 now leads" in states["source"]["hint"]
            move("#e2");before=capture_png("before-second")
            page.locator("#e2").uncheck();snapshot("second",4,"#ranking tr.target td:nth-child(2)",before)
            assert states["second"]["leaders"]==[[7,"1/5"],[8,"1/5"]]
    assert not errors,errors
    return dict(rendered_frames=frames,focus_bounds={}),states

def verify_existing():
    """Verify the original recording against the current read-only guidance renderer."""
    old=json.loads((HERE/"verification.json").read_bytes())
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    receipt=json.loads((EXHIBIT/"guidance-verification.json").read_bytes())
    assert sha256((EXHIBIT/"case.html").read_bytes()).hexdigest()==receipt["page_sha256"]
    with TemporaryDirectory(prefix="verify-",dir=HERE) as name:
        work=Path(name)
        captured,states=capture(work)
        voice,spans=pipeline.media.voice(work,scenes)
        assert states==old["ui"] and voice==old["voice"] and spans==[t["frames"] for t in old["timeline"]]
        for (key,chapter,line),record in zip(scenes,old["timeline"],strict=True):
            image=pipeline.media.artwork(work,captured["rendered_frames"][key][0],chapter,line,"final-"+key+".png")
            assert pipeline.media.digest(work/image)==record["render_sha256"],key
        proof=pipeline.media.verify_media(work,HERE,old["timeline"])
        for field in ("file_sha256","captions_sha256","ffprobe","decoded_full_file"):
            assert proof[field]==old[field]
    print(proof["ffprobe"]["format"],len(scenes),"verified scenes and identical captioned frame hashes")


if __name__=="__main__":
    if sys.argv[1:]==["--verify"]:
        verify_existing()
    else:
        pipeline.HERE,pipeline.HTML,pipeline.capture=HERE,EXHIBIT/"case.html",capture
        pipeline.main()
    assert (HERE/"walkthrough.mp4").stat().st_size<1_500_000
