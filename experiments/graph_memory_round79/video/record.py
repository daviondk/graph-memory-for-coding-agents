"""Record four real interactions with the R79 rank-map service; check decoded frames against the browser."""
import argparse
from hashlib import sha256
from importlib.util import module_from_spec,spec_from_file_location
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from PIL import Image,ImageOps
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
spec=spec_from_file_location("media",HERE.parents[1]/"graph_memory_round76/video/record.py")
media=module_from_spec(spec)
spec.loader.exec_module(media)
SIZE={"width":1120,"height":740}
CLIP=HERE/"walkthrough.mp4"
TARGET="2294396424787878"
OTHER="4398629992828650"
SCENES=[
    ("single","Six recorded searches mention 32 files. Ask when one file ranks second.\nIt is the runner-up in eight of the 32 combinations of retained groups."),
    ("withdraw","Clear G2. The leader stays first, and the target now ranks second.\nThe map still covers every world. Only the displayed SQL ranking changes."),
    ("batch","Request all 32 files at once. The three plans return identical maps.\nThe bars show fresh timings for this batch on the demonstration machine."),
    ("inspect","Inspect the map for the target in the full batch.\nIts eight qualifying worlds include the selected world with G2 off."),
]
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def write(name,obj):
    (HERE/name).write_bytes((json.dumps(obj,indent=2,sort_keys=True)+"\n").encode())
def read(name):return json.loads((HERE/name).read_bytes())
def capture(folder,recording):
    args=dict(record_video_dir=str(folder),record_video_size=SIZE) if recording else {}
    svc=subprocess.Popen([sys.executable,"-B",str(HERE.parent/"exhibit/serve.py"),"--port","0"],stdout=subprocess.PIPE,text=True,
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    refs,states,clock={}, {}, []
    try:
        url=svc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        with sync_playwright() as pw:
            binary=os.getenv("PAPER_CHROMIUM") or next((p for p in ["C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                "C:/Program Files/Google/Chrome/Application/chrome.exe"] if Path(p).exists()),None)
            browser=pw.chromium.launch(headless=True,executable_path=binary)
            try:
                ctx=browser.new_context(viewport=SIZE,screen=SIZE,device_scale_factor=1,**args)
                start=monotonic()
                page=ctx.new_page()
                for key,_ in SCENES:
                    if key=="single":
                        page.goto(url)
                        page.wait_for_function("document.querySelector('#raw').href.includes('world=31')")
                        assert page.locator("#target").input_value()==TARGET
                    elif key=="withdraw":
                        page.locator("#groups input").nth(1).uncheck()
                        page.wait_for_function("document.querySelector('#raw').href.includes('world=29')")
                    elif key=="batch":
                        page.locator("#batch").select_option("all")
                        page.wait_for_function("document.querySelector('#files').children.length===32")
                    else:
                        page.locator(".sources").scroll_into_view_if_needed()
                        page.locator("#files tr").filter(has_text=TARGET).scroll_into_view_if_needed()
                    mode="all" if key in ("batch","inspect") else "single"
                    mask="31" if key=="single" else "29"
                    targetrow=page.locator("#files tr").filter(has_text=TARGET)
                    if key!="inspect":
                        page.evaluate("window.scrollTo(0,document.querySelector('.layout').offsetTop-8)")
                    page.wait_for_timeout(200)
                    assert page.locator("#batch").input_value()==mode and ("world="+mask) in page.locator("#raw").get_attribute("href")
                    second=page.locator("#top tr").nth(1).locator("td").nth(1).inner_text()
                    assert second==(OTHER if key=="single" else TARGET)
                    assert targetrow.locator("td").nth(1).inner_text()=="8 / 32"
                    assert targetrow.locator("td").nth(2).inner_text()==("No" if key=="single" else "Yes")
                    proof=page.locator("#proof code").inner_text()
                    assert len(proof)==64
                    states[key]=dict(target=TARGET,second=second,batch=mode,retained=int(mask),map_hash=proof,
                                     target_worlds=8,worlds=32,requested=page.locator("#files tr").count())
                    photo=Image.open(BytesIO(page.screenshot())).convert("RGB")
                    selected=[targetrow,page.locator(".box-wide h2")] if key=="inspect" else [page.locator("#status"),page.locator("#groups"),page.locator("#top tr").nth(1)]
                    refs[key]=[]
                    for elem in selected:
                        box=elem.bounding_box()
                        bounds=tuple(round(n) for n in (box["x"],box["y"],box["x"]+box["width"],box["y"]+box["height"]))
                        assert min(bounds)>=0 and bounds[2]<=SIZE["width"] and bounds[3]<=SIZE["height"],(key,bounds)
                        refs[key].append((bounds,photo.crop(bounds)))
                    clock.append(monotonic()-start)
                    if recording:page.wait_for_timeout(5800)
                end=monotonic()-start
                rec=page.video
                ctx.close()
                movie=rec.path() if rec else None
            finally:browser.close()
    finally:svc.terminate();svc.wait(timeout=12)
    return movie,clock,end,refs,states

def encode(folder,movie,clock,end):
    length=float(media.probe(movie)["format"]["duration"])
    offset=end-length
    start=max(0,clock[0]-offset+.16)
    duration=int((length-start-.16)*25)/25
    assert duration>=21
    marks=[0.0]+[round((t-offset-start)*25)/25 for t in clock[1:]]
    spans=list(zip(marks,marks[1:]+[duration]))
    timeline=[dict(scene=k,start=a,end=b) for (a,b),(k,_) in zip(spans,SCENES)]
    srt="\n\n".join(f"{n}\n{media.stamp(a)} --> {media.stamp(b)}\n{cap}" for n,((a,b),(_,cap)) in enumerate(zip(spans,SCENES),1))+"\n"
    (folder/"captions.srt").write_bytes(srt.encode())
    (HERE/"captions.srt").write_bytes(srt.encode())
    style="FontName=Arial,FontSize=12,Alignment=2,MarginV=7,Outline=0,Shadow=0,PrimaryColour=&H00FFFFFF"
    filters=f"fps=25,setsar=1,pad=1120:854:0:0:color=0x142C32,subtitles=captions.srt:force_style='{style}'"
    media.run("ffmpeg","-v","error","-y","-ss",f"{start:.3f}","-i",movie,"-t",f"{duration:.3f}",
        "-vf",filters,"-an","-c:v","libx264","-pix_fmt","yuv420p","-preset","veryfast","-crf","20","-movflags","+faststart",CLIP,cwd=folder)
    write("timeline.json",timeline)
    return timeline

def check_media():
    meta=media.probe(CLIP)
    assert [s["codec_name"] for s in meta["streams"]]==["h264"]
    s=meta["streams"][0]
    assert (s["width"],s["height"],s["pix_fmt"])==(1120,854,"yuv420p")
    assert 20<float(meta["format"]["duration"])<60 and int(meta["format"]["size"])<1_500_000
    media.run("ffmpeg","-v","error","-xerror","-i",CLIP,"-f","null","-")
    return meta

def verify(timeline,states,refs,save_frames):
    meta=check_media()
    assert [r["scene"] for r in timeline]==[k for k,_ in SCENES]
    sheet=Image.new("RGB",(1120,854),"white")
    errors={}
    for i,r in enumerate(timeline):
        key=r["scene"]
        ts=(r["start"]+r["end"])/2
        raw=media.run("ffmpeg","-v","error","-ss",f"{ts:.3f}","-i",CLIP,"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","-",capture=True)
        frame=Image.frombytes("RGB",(1120,854),raw)
        errors[key]=[round(media.error(frame.crop(box),image),3) for box,image in refs[key]]
        assert max(errors[key])<10,(key,errors[key])
        small=frame.resize((560,427),Image.Resampling.LANCZOS)
        sheet.paste(small,((i%2)*560,(i//2)*427))
    if save_frames:sheet.save(HERE/"frames.jpg",quality=89,optimize=True)
    else:
        with Image.open(HERE/"frames.jpg") as old:assert media.error(sheet,old.convert("RGB"))<3.0
    return dict(ffprobe=meta,full_decode=True,states=states,crop_errors=errors,
                sha256={p.name:digest(p) for p in (CLIP,HERE/"captions.srt",HERE/"timeline.json",HERE/"frames.jpg")})

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--quick",action="store_true")
    opt=cli.parse_args()
    if opt.quick:
        receipt=read("verification.json")
        assert check_media()==receipt["ffprobe"] and receipt["full_decode"]
        assert all(digest(HERE/name)==s for name,s in receipt["sha256"].items())
        print("Decoded and verified the committed video, captions and four-frame contact sheet.")
    else:
        with TemporaryDirectory(dir=HERE,prefix=".capture-") as work:
            folder=Path(work)
            movie,clock,end,refs,states=capture(folder,not opt.verify)
            timeline=read("timeline.json") if opt.verify else encode(folder,movie,clock,end)
            new=verify(timeline,states,refs,not opt.verify)
            if opt.verify:
                old=read("verification.json")
                assert all(old[k]==new[k] for k in ("ffprobe","states","sha256","full_decode"))
            else:write("verification.json",new)
        print(new["ffprobe"],new["crop_errors"])
