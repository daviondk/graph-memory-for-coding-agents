"""Record and verify an English walkthrough of six live states of the Spring exhibit."""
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
from browser_check import match
from engine import world
from serve import Handler

W,H,VIEW=1130,890,786
FPS,SECONDS=10,5
VIDEO=HERE/"walkthrough.mp4"
SCENES=[
    ("memo",8,"QueryMemo","top","A recorded Cursor session","Cursor opens F4. Search S0 contains F4 and five other files."),
    ("memo",40,"QueryMemo","cost","A different file, the same search","F1 was in S0 as well. A cache keyed by file now asks SQLite."),
    ("sketch",47,"InternPool","cost","A full search was evicted","The dictionary has eight of nine lists. SQLite returns four matching sources."),
    ("sketch",47,"HybridLRU","state","Keep a sketch of the evicted list","S2 cannot contain F1. The four matching sources are available locally."),
    ("dictionary",70,"PlusBoth","cost","Separate sketches need a lookup","The per-source plan makes one SQL call here. Inspect the returned bytes."),
    ("dictionary",70,"HybridLRU","state","A shared dictionary fits all eleven lists","HybridLRU uses 285 of 287 bytes and answers this file open locally.")
]


def font(sz,bold=False):
    for name in (("C:/Windows/Fonts/segoeuib.ttf","DejaVuSans-Bold.ttf") if bold else
                 ("C:/Windows/Fonts/segoeui.ttf","DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name,sz)
        except OSError:
            pass
    raise ValueError("Install Segoe UI or DejaVu Sans for video captions")


def capture(channel):
    out=[]
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        worker=Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel=channel or None)
                try:
                    page=browser.new_page(viewport={"width":W,"height":VIEW},device_scale_factor=1)
                    for case,step,plan,area,title,caption in SCENES:
                        url=f"http://127.0.0.1:{server.server_port}/?case={case}&step={step}&plan={plan}"
                        page.goto(url,wait_until="networkidle")
                        data=world(step,plan,case)
                        match(page,data)
                        if area=="cost" and data["selected"]["selects"]:
                            page.locator("#sql-details summary").click()
                        selector={"cost":".policies","state":".grid","top":"header"}[area]
                        page.evaluate("s=>window.scrollTo(0,document.querySelector(s).getBoundingClientRect().top + scrollY - 12)",selector)
                        page.mouse.move(2,2)
                        shot=Image.open(BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
                        out_image=Image.new("RGB",(W,H),"#13372f")
                        out_image.paste(shot,(0,0))
                        draw=ImageDraw.Draw(out_image)
                        draw.rectangle((0,VIEW,W,VIEW+2),fill="#91bf80")
                        draw.text((34,VIEW+12),title,font=font(18,True),fill="#b7e5a2")
                        assert draw.textlength(caption,font=font(24))<W-68
                        draw.text((34,VIEW+44),caption,font=font(24),fill="white")
                        out.append(out_image)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()
    return out


def record(frames):
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        d=Path(name)
        lines=["ffconcat version 1.0"]
        for i,frame in enumerate(frames):
            frame.save(d/f"s{i}.png")
            lines.extend([f"file 's{i}.png'",f"duration {SECONDS}"])
        lines.append(f"file 's{len(frames)-1}.png'")
        (d/"list.txt").write_text("\n".join(lines)+"\n",encoding="ascii")
        subprocess.run(["ffmpeg","-v","error","-nostdin","-f","concat","-safe","0","-i","list.txt",
                        "-vf",f"fps={FPS},format=yuv420p","-c:v","libx264","-preset","fast","-crf","17",
                        "-g",str(SECONDS*FPS),"-frames:v",str(len(frames)*SECONDS*FPS),"-movflags","+faststart",
                        "-n",str(VIDEO)],cwd=d,check=True)


def verify(frames):
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(VIDEO)]))
    stream,=probe["streams"]
    assert stream["codec_name"]=="h264" and (stream["width"],stream["height"])==(W,H)
    assert int(stream["nb_frames"])==len(frames)*FPS*SECONDS and abs(float(probe["format"]["duration"])-len(frames)*SECONDS)<.01
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(VIDEO),"-f","null","-"],check=True)
    for i,frame in enumerate(frames):
        data=subprocess.check_output(["ffmpeg","-v","error","-ss",str(i*SECONDS+1),"-i",str(VIDEO),
                                      "-frames:v","1","-c:v","png","-f","image2pipe","-"])
        actual=np.asarray(Image.open(BytesIO(data)).convert("RGB"),dtype=float)
        expected=np.asarray(frame,dtype=float)
        for area in (slice(0,VIEW),slice(VIEW,H)):
            assert np.mean(np.abs(actual[area]-expected[area]))<3.5,(i,area)
    print("Verified",len(frames),"live SQLite browser states and",stream["nb_frames"],"decoded frames;",
          VIDEO.stat().st_size,"bytes;",sha256(VIDEO.read_bytes()).hexdigest())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record",action="store_true")
    mode.add_argument("--verify",action="store_true")
    cli.add_argument("--channel",default="msedge")
    arg=cli.parse_args()
    frames=capture(arg.channel)
    if arg.record:
        record(frames)
        frames=capture(arg.channel)
    verify(frames)
