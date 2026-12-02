"""Record actual browser interactions and verify six sampled video scenes against live SQLite."""
import argparse
from hashlib import sha256
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright


HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"exhibit"))
from engine import world
from serve import Handler
from browser_check import check_page

WIDTH,VIEW,HEIGHT=1180,766,876
FPS,SECONDS=8,5
VIDEO=HERE/"archive-explorer.mp4"
SCENES=[
    ("Replay an observed file open","Choose from 99 Cursor sessions and 1,121 file opens."),
    ("One file belongs to three searches","For F15, the unfiltered dictionary lookup transfers 258 bytes."),
    ("Send the source predicate","S1 and S2 are already local. Request S0 and the exchange falls to 131 bytes."),
    ("Reuse known rows at both ends","The shared word dictionary reduces the reply from 111 to 96 bytes."),
    ("Compare the stronger codec","DEFLATE and relative-row coding also reach a 96-byte reply on this open."),
    ("Avoid the lookup entirely","At step 34 the hybrid answers locally. The dictionary needs one SELECT and 52 bytes.")
]


def font(size,bold=False):
    for name in (("C:/Windows/Fonts/segoeuib.ttf","DejaVuSans-Bold.ttf") if bold else
                 ("C:/Windows/Fonts/segoeui.ttf","DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name,size)
        except OSError:
            pass
    raise RuntimeError("Segoe UI or DejaVu Sans font required for video captions")


TITLE=font(20,True)
CAPTION=font(23)


def annotate(screenshot,scene):
    browser=Image.open(BytesIO(screenshot)).convert("RGB")
    assert browser.size==(WIDTH,VIEW)
    image=Image.new("RGB",(WIDTH,HEIGHT),"#123e43")
    image.paste(browser)
    canvas=ImageDraw.Draw(image)
    canvas.rectangle((0,VIEW,WIDTH,VIEW+3),fill="#dfa96e")
    title,subtitle=SCENES[scene]
    for line,face,y,col in ((title,TITLE,VIEW+13,"#ffcf97"),(subtitle,CAPTION,VIEW+51,"#ffffff")):
        assert canvas.textlength(line,font=face)<WIDTH-64
        canvas.text((29,y),line,font=face,fill=col)
    return image


def interact(page,index,sc):
    if index==0:
        config=sc["filter"]
    elif index==1:
        page.locator("#predicate").select_option("Global")
        config=sc["filter"] | {"predicate":"Global"}
    elif index==2:
        page.locator("#predicate").select_option("Pushdown")
        page.locator("#sqlbox summary").click()
        config=sc["filter"]
    elif index==3:
        page.locator('[data-scene="context"]').click()
        page.locator("#sizesbox summary").click()
        config=sc["context"]
    elif index==4:
        page.locator("#contrast").select_option("standard")
        config=sc["context"]
    else:
        page.locator('[data-scene="eviction"]').click()
        config=sc["eviction"]
    page.wait_for_function("document.body.dataset.ready==='true'")
    obj=check_page(page,config)
    if index==0:
        assert page.locator("#session option").count()==99
    elif index in (1,2):
        assert obj["used"]==(258 if index==1 else 131) and [k for k,_ in obj["answer"]]==[0,1,2]
    elif index in (3,4):
        assert obj["candidate_sizes"]["Control"]==111 and obj["candidate_sizes"]["Shared"]==obj["candidate_sizes"]["Standard"]==96
        assert obj["anchors"]==[1,2] and obj["decoded"]==[0]
    else:
        assert not obj["sql"] and obj["used"]==0 and page.locator("#comparison tr").nth(1).locator("td").last.inner_text()=="52 B"
    expected=[(131,258),(258,131),(131,258),(107,122),(107,107),(0,52)][index]
    actual=tuple(int(x.inner_text().split()[0]) for x in page.locator("#comparison tr td:last-child").all())
    assert actual==expected,(index,actual,expected)
    return [0,190,420,310,305,295][index]


def run(channel, output=None):
    references=[]
    sc=json.loads((HERE.parent/"exhibit/scenes.json").read_bytes())
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        worker=Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel=channel or None)
                try:
                    page=browser.new_page(viewport={"width":WIDTH,"height":VIEW},device_scale_factor=1)
                    page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="networkidle")
                    for i in range(len(SCENES)):
                        target=interact(page,i,sc)
                        start=page.evaluate("window.scrollY")
                        # Capture the live page during the scroll and after the controls have changed.
                        indices=range(SECONDS*FPS) if output else [SECONDS*FPS-1]
                        for tick in indices:
                            t=min(1.,tick/12.)
                            ease=t*t*(3-2*t)
                            pos=round(start+(target-start)*ease)
                            page.evaluate("y=>window.scrollTo(0,y)",pos)
                            frame=annotate(page.screenshot(animations="disabled"),i)
                            if tick==SECONDS*FPS-1:
                                references.append(frame)
                            if output:
                                output.write(frame.tobytes())
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()
    return references


def record(channel):
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        dest=Path(name)/VIDEO.name
        proc=subprocess.Popen(["ffmpeg","-v","error","-nostdin","-f","rawvideo","-pix_fmt","rgb24","-s",
                               f"{WIDTH}x{HEIGHT}","-r",str(FPS),"-i","pipe:0","-an","-c:v","libx264",
                               "-pix_fmt","yuv420p","-preset","fast","-crf","17","-g",str(SECONDS*FPS),
                               "-movflags","+faststart","-n",str(dest)],stdin=subprocess.PIPE)
        try:
            run(channel,proc.stdin)
        finally:
            proc.stdin.close()
            code=proc.wait(timeout=45)
        if code:
            raise RuntimeError("H.264 encoding failed")
        dest.replace(VIDEO)


def verify(channel,preview):
    frames=run(channel)
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(VIDEO)]))
    stream,=probe["streams"]
    n=len(frames)*SECONDS*FPS
    assert stream["codec_name"]=="h264" and stream["pix_fmt"]=="yuv420p" and (stream["width"],stream["height"])==(WIDTH,HEIGHT)
    assert int(stream["nb_frames"])==n and abs(float(probe["format"]["duration"])-len(frames)*SECONDS)<.01
    assert 0<VIDEO.stat().st_size<50_000_000
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(VIDEO),"-f","null","-"],check=True)
    samples=[]
    for i,expected in enumerate(frames):
        stamp=i*SECONDS+SECONDS-1
        raw=subprocess.check_output(["ffmpeg","-v","error","-ss",str(stamp),"-i",str(VIDEO),
                                     "-frames:v","1","-c:v","png","-f","image2pipe","-"])
        frame=Image.open(BytesIO(raw)).convert("RGB")
        observed=np.asarray(frame,float)
        correct=np.asarray(expected,float)
        for area in (slice(0,VIEW),slice(VIEW,HEIGHT)):
            assert np.mean(np.abs(observed[area]-correct[area]))<3.6,(i,area)
        samples.append(frame)
    if preview:
        w,h=WIDTH//2,HEIGHT//2
        sheet=Image.new("RGB",(2*w,3*h))
        for i,im in enumerate(samples):
            sheet.paste(im.resize((w,h)),((i%2)*w,(i//2)*h))
        sheet.save(preview)
    print("Verified",n,"decoded frames,",len(frames)*SECONDS,"seconds, six live SQL comparisons,",
          VIDEO.stat().st_size,"bytes, SHA-256",sha256(VIDEO.read_bytes()).hexdigest())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record",action="store_true")
    mode.add_argument("--verify",action="store_true")
    cli.add_argument("--channel",default="msedge")
    cli.add_argument("--preview",type=Path)
    args=cli.parse_args()
    if args.record:
        record(args.channel)
    verify(args.channel,args.preview)
