"""Add an actual browser capture of conditional pinning to the preceding video."""
from contextlib import contextmanager
from hashlib import sha256
from importlib.util import module_from_spec,spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from urllib.request import urlopen
from PIL import Image
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round76/video"
EXHIBIT=HERE.parent/"exhibit"
spec=spec_from_file_location("previous_media",OLD/"record.py")
media=module_from_spec(spec);spec.loader.exec_module(media)
OUTPUT=HERE/"walkthrough.mp4"
SCENES=[
 ("g4","Keep G4","19 file mentions","G4 kept","F14 starts sixteenth. Keep G4 alone. SQL still puts F14 second\nfor a minimum withdrawal cost of 19 mentions."),
 ("g6","Keep G6","19 file mentions","G6 kept","Keep G6 instead. A different set of withdrawn searches\nalso places F14 second for 19 mentions."),
 ("both","Keep both","Rank 2 is unreachable","G4, G6","Keep G4 and G6 together. No admissible history places F14 second.\nTwo individually free choices can be incompatible."),
 ("g7","Keep G7","25 file mentions","6 extra","Keep only G7. The witness exists again, at a cost of 25 mentions.\nSQLite independently verifies the second position."),
]


@contextmanager
def archive_url():
    url="http://127.0.0.1:8777"
    try:
        with urlopen(url+"/pins",timeout=.4) as resp:
            assert resp.read()==(EXHIBIT/"index.html").read_bytes()
    except OSError:
        sys.path.insert(0,str(EXHIBIT))
        from serve import archive,handler,ThreadingHTTPServer
        with archive(None) as db:
            class Quiet(handler(db)):
                def log_message(self,*args):pass
            with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http:
                t=Thread(target=http.serve_forever,daemon=True);t.start()
                try:yield f"http://127.0.0.1:{http.server_port}/pins"
                finally:http.shutdown();t.join()
    else:
        yield url+"/pins"


def capture(tmp,recording):
    options=dict(record_video_dir=str(tmp),record_video_size=media.SIZE) if recording else {}
    shots={}; clock=[]
    with archive_url() as url,sync_playwright() as pw:
        exe=next((str(Path(p)) for p in ("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
             "C:/Program Files/Google/Chrome/Application/chrome.exe") if Path(p).exists()),None)
        browser=pw.chromium.launch(headless=True,executable_path=exe)
        try:
            ctx=browser.new_context(viewport=media.SIZE,**options)
            t0=monotonic(); page=ctx.new_page(); page.goto(url)
            for key,control,headline,detail,_ in SCENES:
                if key=="g7":
                    page.get_by_role("button",name="Reset",exact=True).click()
                    page.wait_for_function("document.querySelector('#detail').textContent.startsWith('All optional')")
                    page.get_by_role("checkbox",name=control,exact=True).check()
                else:
                    page.get_by_role("button",name=control,exact=True).click()
                page.wait_for_function("([h,d])=>headline.textContent===h && detail.textContent.includes(d)",arg=[headline,detail])
                if key!="both":
                    assert "F14" in page.locator("tr.target").inner_text()
                assert "F14 starts at rank 16" in page.locator("#lead").inner_text()
                # Independently inspect the checkboxes, as the headline is the same for G4/G6.
                flags=[el.get_attribute("aria-label") for el in page.locator("input:checked").all()]
                assert flags=={"g4":["Keep G4"],"g6":["Keep G6"],"both":["Keep G4","Keep G6"],"g7":["Keep G7"]}[key]
                snap=Image.open(BytesIO(page.screenshot())).convert("RGB")
                regions=[]
                for selector in ("#headline","#detail","input[aria-label='Keep G4']","input[aria-label='Keep G6']","input[aria-label='Keep G7']"):
                    b=page.locator(selector).bounding_box()
                    x,y=round(b["x"]),round(b["y"])
                    box=(x,y,x+round(b["width"]),y+round(b["height"]))
                    regions.append((box,snap.crop(box)))
                shots[key]=regions
                clock.append(monotonic()-t0)
                if recording:page.wait_for_timeout(4300 if key!="both" else 5300)
            end=monotonic()-t0;video=page.video;ctx.close()
            path=video.path() if video else None
        finally:
            browser.close()
    return path,clock,end,shots


def verify(timeline,shots):
    meta=media.probe(OUTPUT)
    assert int(meta["format"]["size"])<2_000_000 and float(meta["format"]["duration"])<300
    assert {s["codec_name"] for s in meta["streams"]}=={"h264","aac"}
    media.run("ffmpeg","-v","error","-i",OUTPUT,"-f","null","-")
    old=[]
    for t in (5,15,25,36,43,48,53,58):
        diff=media.error(media.frame(OLD/"walkthrough.mp4",t),media.frame(OUTPUT,t))
        assert diff<4,(t,diff)
        old.append(round(diff,3))
    errors={}
    for chapter in timeline:
        key=chapter["scene"]
        decoded=media.frame(OUTPUT,(chapter["start"]+chapter["end"])/2)
        ds=[media.error(decoded.crop(box),wanted) for box,wanted in shots[key]]
        assert max(ds)<12,(key,ds)
        # Compare actual encoded check marks against both live checked and unchecked references.
        for region in (2,3,4):
            box,same=shots[key][region]
            actual=decoded.crop(box)
            if region==2: opposite="g6" if key in ("g4","both") else "g4"
            if region==3: opposite="g4" if key in ("g6","both") else "g6"
            if region==4: opposite="g4" if key=="g7" else "g7"
            assert media.error(actual,shots[opposite][region][1])>ds[region]+8,(key,region)
        errors[key]=[round(x,3) for x in ds]
    return dict(file_sha256=sha256(OUTPUT.read_bytes()).hexdigest(),captions_sha256=sha256((HERE/"captions.srt").read_bytes()).hexdigest(),
                source_mp4_sha256=sha256((OLD/"walkthrough.mp4").read_bytes()).hexdigest(),
                ffprobe=meta,prior_errors=old,new_errors=errors,full_decode=True)


if __name__=="__main__":
    verify_mode="--verify" in sys.argv
    with TemporaryDirectory(dir=HERE,prefix=".work-") as name:
        tmp=Path(name)
        raw,clock,end,shots=capture(tmp,not verify_mode)
        if verify_mode: timeline=json.loads((HERE/"timeline.json").read_bytes())
        else:
            media.OLD,media.HERE,media.OUTPUT=OLD,HERE,OUTPUT
            media.SCENES=[(key,None,None,s) for key,_,_,_,s in SCENES]
            original_srt=media.srt
            media.srt=lambda spans,index,offset: original_srt(spans,9 if index==5 else index,offset)
            timeline=media.video_clip(tmp,raw,clock,end)
        result=verify(timeline,shots)
    filename=HERE/"verification.json"
    if verify_mode:
        expected=json.loads(filename.read_bytes())
        assert all(result[k]==expected[k] for k in ("file_sha256","captions_sha256","source_mp4_sha256","ffprobe","full_decode"))
    else:
        filename.write_bytes((json.dumps(result,sort_keys=True,indent=2)+"\n").encode())
    print(result,flush=True)
