"""Record actual exhibit frames and verify them against a fresh localhost browser replay."""
import argparse
from contextlib import contextmanager
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

import numpy as np
from PIL import Image,ImageDraw,ImageFont
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"exhibit"))
from serve import server
from engine import SQL, state

CLIP = HERE/"walkthrough.mp4"
WIDTH, VIEW, HEIGHT = 1280, 800, 896
FPS, SECONDS = 10, 4
SCENES = [
    ("hit","Archived hit","A real Cursor Read finds F32. Adaptive holds 26 bytes and receives one byte."),
    ("reply","Inside the lookup","The query and SQLite reply reconstruct all five file IDs in their original order."),
    ("miss","Archived miss","F33 matches no tag. Adaptive proves absence locally and skips the SELECT."),
    ("false","Constructed false positive","Changing a high bit preserves the tag. SQLite checks the address and finds no row."),
    ("source","Change of source","These five constructed IDs share a tag. All five positions survive the local filter."),
    ("depth","Adaptive depth","A sixth tag bit would require nine reply bits. Adaptive stops at five.")
]


def font(size,bold=False):
    for name in (("C:/Windows/Fonts/segoeuib.ttf","DejaVuSans-Bold.ttf") if bold
                 else ("C:/Windows/Fonts/segoeui.ttf","DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name,size)
        except OSError:
            pass
    raise RuntimeError("Segoe UI or DejaVu Sans is needed for caption verification")


def caption(frame,title,text):
    screen=Image.new("RGB",(WIDTH,HEIGHT),"#123235")
    screen.paste(frame,(0,0))
    draw=ImageDraw.Draw(screen)
    a,b=font(17,True),font(26)
    assert draw.textlength(text,font=b)<WIDTH-86
    draw.rectangle((0,VIEW,WIDTH,VIEW+2),fill="#90d5a5")
    draw.text((40,VIEW+10),title,font=a,fill="#b9f4ad")
    draw.text((40,VIEW+35),text,font=b,fill="#ffffff")
    return screen


@contextmanager
def local():
    with server(0) as srv:
        t=threading.Thread(target=srv.serve_forever,daemon=True)
        t.start()
        try:
            yield f"http://127.0.0.1:{srv.server_port}/"
        finally:
            srv.shutdown()
            t.join()


def anchor(page,which):
    if which=="controls":
        page.evaluate("window.scrollTo(0,document.querySelector('.controls').getBoundingClientRect().top + scrollY - 12)")
    else:
        page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
    page.mouse.move(2,2)


def frames(channel):
    captures=[]
    with local() as url,sync_playwright() as pw:
        browser=pw.chromium.launch(channel=channel or None)
        page=browser.new_page(viewport={"width":WIDTH,"height":VIEW},device_scale_factor=1)
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.goto(url)
        for key,title,line in SCENES:
            source="collision" if key in ("source","depth") else "archive"
            query="hit" if key in ("hit","reply") else "miss" if key=="miss" else "false"
            if key=="source":
                page.select_option("#source","collision")
            if key in ("hit","miss","false"):
                page.locator(f'[data-probe="{query}"]').click()
            page.locator(f'body[data-ready="{source}/{query}/Adaptive"]').wait_for()
            want_open=key in ("reply","false","depth")
            if page.locator("details").evaluate("el=>el.open")!=want_open:
                page.locator("summary").click()
            anchor(page,"bottom" if want_open else "controls")
            real=state(source,query)
            adaptive=real["methods"][2]
            assert page.locator("#query").inner_text()=="0x"+real["query"]
            cells=page.locator('tr[data-method="Adaptive"] td').all_inner_texts()
            assert cells[1:]==["26 B",str(adaptive["width"]),
                              ", ".join(str(i+1) for i in adaptive["matching"]) or "None",
                              str(adaptive["sql"]),str(adaptive["payload_bytes"])+" B",str(adaptive["model_bytes"])+" B"]
            actual=page.locator("#answer li").all_inner_texts()
            assert actual==[name+" · "+w for name,w in zip(real["labels"],adaptive["answer"])]
            if adaptive["sql"]:
                assert page.locator("#statement").text_content()==SQL
            else:
                assert page.locator("#statement").text_content()=="No SELECT issued"
            regions= (["#statement","#blob","#decision","#reason",'tr[data-method="Adaptive"]'] if want_open else
                      ["#source-name","#query","#slots",'tr[data-method="Adaptive"]','tr[data-method="Xor"]'])
            boxes=[]
            shot=Image.open(BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
            for selector in regions:
                rect=page.locator(selector).bounding_box()
                x,y,w,h=(rect[k] for k in ("x","y","width","height"))
                box=tuple(round(i) for i in (max(0,x),max(0,y),min(WIDTH,x+w),min(VIEW,y+h)))
                assert box[2]-box[0]>25 and box[3]-box[1]>5,(key,selector,box)
                boxes.append((selector,box))
            screen=caption(shot,title,line)
            boxes.append(("caption",(0,VIEW,WIDTH,HEIGHT)))
            captures.append((screen,boxes))
        assert not errors,errors
        browser.close()
    return captures


def record(captures,destination):
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d)
        lines=["ffconcat version 1.0"]
        for n,(screen,_) in enumerate(captures):
            screen.save(folder/f"scene{n}.png")
            lines.extend([f"file 'scene{n}.png'",f"duration {SECONDS}"])
        lines.append(f"file 'scene{len(captures)-1}.png'")
        (folder/"frames.txt").write_text("\n".join(lines)+"\n",encoding="ascii")
        subprocess.run(["ffmpeg","-v","error","-nostdin","-f","concat","-safe","0","-i","frames.txt",
                        "-vf",f"fps={FPS},format=yuv420p","-c:v","libx264","-preset","slow","-crf","18",
                        "-g",str(FPS*SECONDS),"-frames:v",str(FPS*SECONDS*len(SCENES)),"-movflags","+faststart",
                        "-n",str(destination)],cwd=d,check=True)


def verify(captures,path):
    meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)]))
    video,=meta["streams"]
    n=len(SCENES)*SECONDS*FPS
    assert (video["codec_name"],video["width"],video["height"],int(video["nb_frames"]))==("h264",WIDTH,HEIGHT,n)
    assert abs(float(video["duration"])-n/FPS)<.05 and video["pix_fmt"]=="yuv420p"
    assert 0<path.stat().st_size<2_000_000
    # Decode the entire stream to detect broken frames. Sample the center of every
    # scene separately for pixel comparison against a new browser render and subtitles.
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(path),"-f","null","-"],check=True)
    roi,peak=0,0
    for i,(real,boxes) in enumerate(captures):
        tick=i*SECONDS+SECONDS/2
        encoded=subprocess.check_output(["ffmpeg","-v","error","-ss",str(tick),"-i",str(path),
                         "-frames:v","1","-c:v","png","-f","image2pipe","-"])
        frame=Image.open(BytesIO(encoded)).convert("RGB")
        expected=np.asarray(real,dtype=np.int16)
        actual=np.asarray(frame,dtype=np.int16)
        signed=expected-actual
        diff=np.abs(signed)
        assert np.mean(diff)<3.5,(i,float(np.mean(diff)))
        # 4:2:0 subsampling changes RGB fringes on ClearType text; compare
        # letter shapes at full luminance resolution inside the smaller regions.
        luma=np.abs(signed @ np.array([.2126,.7152,.0722]))
        for selector,(x,y,x1,y1) in boxes:
            err=float(luma[y:y1,x:x1].mean())
            assert err<3.5,(i,selector,err)
            roi+=1
            peak=max(peak,err)
    print(f"{n} decodable frames; {len(captures)} browser scenes; {roi} checked regions; "
          f"largest regional mean luma error {peak:.2f}/255; {path.stat().st_size} bytes; "
          f"SHA-256 {hashlib.sha256(path.read_bytes()).hexdigest()}")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--record",action="store_true")
    cli.add_argument("--channel",default="msedge")
    cli.add_argument("--out",type=Path,default=CLIP)
    args=cli.parse_args()
    if not __debug__ or args.verify==args.record:
        cli.error("choose --record or --verify, without -O")
    pictures=frames(args.channel)
    path=args.out.resolve()
    if args.record:
        record(pictures,path)
        pictures=frames(args.channel)
    verify(pictures,path)
