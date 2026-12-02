"""Create and check a captioned MP4 from the interactive local SQLite exhibit."""
import argparse
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"demo"))
from browser_check import open_scene, ready
from serve import Handler

W,H,CAP,FPS,SECONDS=1220,774,78,6,5
VIDEO=HERE/"agent-memory-replay.mp4"
SCENES=[
    ("Replay a search", "At event 33, the latest search returned F2. The archive knows 17 files."),
    ("Check the outcome", "File F15 was opened next. Search-history order placed it outside the five suggestions."),
    ("Inspect a different ranking", "Learned history promotes F15 to third. Two earlier opens contribute to its score."),
    ("See the query that ran", "SQLite ranks distinct files by their latest search and by confirmed open times."),
    ("Inspect a lost hit", "In a different session, F15 was opened next. Learned history missed it."),
    ("Replay the same evidence", "With the same completed searches, the recency baseline puts F15 third.")
]


def capture():
    guide=json.loads((HERE.parent/"demo/audit.json").read_bytes())["examples"]
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        worker=Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel="msedge")
                try:
                    page=browser.new_page(viewport={"width":W,"height":H},device_scale_factor=1)
                    base=f"http://127.0.0.1:{server.server_port}"
                    def select(method):
                        page.locator("#method").select_option(method)
                        ready(page)
                    def reveal():
                        page.locator("#reveal").click()
                        page.wait_for_selector("#outcome:not([hidden])")
                        assert page.locator("#outcome strong").inner_text()=="Observed file F15"
                    open_scene(page,base,guide["gained"])
                    select("Search")
                    assert "F15" not in page.locator("#rows button").all_inner_texts()
                    yield page.screenshot()
                    reveal()
                    yield page.screenshot()
                    select("Flat")
                    row=page.locator("#rows button").nth(2)
                    assert row.inner_text()=="F15"
                    row.click()
                    reveal()
                    yield page.screenshot()
                    page.locator("summary").click()
                    page.locator("#sql").scroll_into_view_if_needed()
                    assert page.locator("#sql").is_visible()
                    yield page.screenshot()
                    open_scene(page,base,guide["lost"])
                    reveal()
                    assert "Outside" in page.locator("#outcome").inner_text()
                    yield page.screenshot()
                    select("Search")
                    reveal()
                    assert "rank 3" in page.locator("#outcome").inner_text()
                    yield page.screenshot()
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()


def font(size,bold=False):
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"),"DejaVuSans.ttf"):
        try: return ImageFont.truetype(name,size)
        except OSError: pass
    return ImageFont.load_default(size=size)


def frame(raw,scene):
    rgb=Image.new("RGB",(W,H+CAP),"#173c3d")
    rgb.paste(Image.open(io.BytesIO(raw)).convert("RGB"),(0,0))
    draw=ImageDraw.Draw(rgb)
    draw.text((34,H+7),scene[0],fill="white",font=font(23,True))
    draw.text((34,H+42),scene[1],fill="#e1efe9",font=font(17))
    return rgb


def command(args,**kw):
    return subprocess.run(args,check=True,**kw)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record",action="store_true")
    args=cli.parse_args()
    assert shutil.which("ffmpeg") and shutil.which("ffprobe")
    frames=[frame(raw,scene) for raw,scene in zip(capture(),SCENES,strict=True)]
    if args.record:
        cmd=["ffmpeg","-v","error","-nostdin","-n","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H+CAP}",
             "-r",str(FPS),"-i","pipe:0","-c:v","libx264","-preset","fast","-crf","17","-pix_fmt","yuv420p",
             "-movflags","+faststart",str(VIDEO)]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
            for img in frames:
                data=img.tobytes()
                for _ in range(SECONDS*FPS):
                    proc.stdin.write(data)
            proc.stdin.close()
            assert proc.wait()==0
    fields=command(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
                    "stream=codec_name,width,height,nb_frames,duration","-of","json",str(VIDEO)],capture_output=True)
    s=json.loads(fields.stdout)["streams"][0]
    assert (s["codec_name"],s["width"],s["height"])==("h264",W,H+CAP)
    assert int(s["nb_frames"])==FPS*SECONDS*len(frames) and float(s["duration"])==SECONDS*len(frames)
    command(["ffmpeg","-v","error","-xerror","-i",str(VIDEO),"-f","null","-"])
    for i,img in enumerate(frames):
        sample=command(["ffmpeg","-v","error","-ss",str(SECONDS*i+1),"-i",str(VIDEO),"-frames:v","1",
                        "-f","rawvideo","-pix_fmt","rgb24","pipe:1"],capture_output=True)
        pixels=np.frombuffer(sample.stdout,dtype=np.uint8).reshape((H+CAP,W,3))
        diff=np.abs(np.asarray(img).astype(float)-pixels)
        assert diff.mean()<4 and np.quantile(diff,.95)<15,(i,diff.mean())
    print(s,len(frames),"browser states verified against decoded frames.")


if __name__=="__main__":
    main()
