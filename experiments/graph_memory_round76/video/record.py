"""Append an actual offline-browser recording to the existing SQLite demonstration."""
from tempfile import TemporaryDirectory
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic
from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round75/exhibit/video"
HTML = HERE.parent / "scale/demo/index.html"
OUTPUT = HERE / "walkthrough.mp4"
SIZE = {"width":1280, "height":690}
SCENES = [
    ("groups", 4,59, "F09 starts fifteenth. Four groups place it second.\nThese four searches or search groups contain 59 file mentions."),
    ("mentions",5,42, "Minimizing file mentions selects five groups containing 42 mentions.\nF09 still ranks second in the replay."),
    ("sixteen",5,42, "One extra group saves 17 mentions. Price each group at 16 units\nand each mention at one. Five groups still cost less."),
    ("seventeen",4,59, "At 17 units per group the costs tie. The explorer chooses four groups.\nAcross 3,434 attainable rank changes, 62 had a cheaper, longer witness."),
]


def run(*args, capture=False, cwd=None):
    return subprocess.run(list(map(str,args)),cwd=cwd,check=True,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL).stdout


def probe(path):
    return json.loads(run("ffprobe","-v","error","-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height,pix_fmt","-of","json",path,capture=True))


def capture_ui(tmp, recording):
    opts = {"record_video_dir":str(tmp), "record_video_size":SIZE} if recording else {}
    refs, clock, states = {}, [], []
    with sync_playwright() as pw:
        exe = next((str(Path(p)) for p in ("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                    "C:/Program Files/Google/Chrome/Application/chrome.exe") if Path(p).exists()),None)
        browser = pw.chromium.launch(headless=True,executable_path=exe)
        try:
            ctx = browser.new_context(viewport=SIZE,**opts)
            start = monotonic()
            page = ctx.new_page()
            page.goto(HTML.as_uri())
            for key, groups, mentions, note in SCENES:
                if key in ("groups","mentions"):
                    page.get_by_role("button", name="Fewest groups" if key=="groups" else "Fewest file mentions").click()
                else:
                    slider = page.locator("#gprice")
                    slider.focus()
                    for _ in range(16 if key=="sixteen" else 1):
                        page.keyboard.press("ArrowRight")
                status = [int(page.locator("#"+s).inner_text()) for s in ("ng","nm")]
                assert status==[groups,mentions]
                assert page.locator("#attained").inner_text()=="F09 moves from rank 15 to rank 2."
                assert page.locator("#ranks tr").nth(1).locator("td").nth(2).inner_text()=="F09"
                targets=[]
                image=Image.open(BytesIO(page.screenshot())).convert("RGB")
                for id_,width in (("ng",33),("nm",58),("attained",230)):
                    b=page.locator("#"+id_).bounding_box()
                    x,y=round(b["x"]),round(b["y"])
                    height=round(b["height"])
                    box=(x,y,x+width,y+height)
                    targets.append((box,image.crop(box)))
                refs[key]=targets
                clock.append(monotonic()-start)
                states.append(dict(scene=key,groups=groups,mentions=mentions,rank=2))
                if recording:
                    page.wait_for_timeout(4800 if key!="seventeen" else 5800)
            end=monotonic()-start
            video = page.video
            ctx.close()
            recording_path = video.path() if video else None
        finally:
            browser.close()
    return recording_path,clock,end,refs,states


def stamp(seconds):
    m,s=divmod(round(seconds*1000),60000)
    sec,ms=divmod(s,1000)
    return f"00:{m:02d}:{sec:02d},{ms:03d}"


def srt(spans, number, offset):
    return "\n\n".join(f"{i}\n{stamp(a+offset)} --> {stamp(b+offset)}\n{note}"
        for i,((a,b),(_,_,_,note)) in enumerate(zip(spans,SCENES),number))+"\n"


def video_clip(tmp,name,clock,end):
    local = Path(name)
    length = float(probe(local)["format"]["duration"])
    # The browser encoder begins at its first frame, shortly after page creation.
    # Align measured actions to the end of the actual recorded track.
    offset=end-length
    start=max(0.0,clock[0]-offset+0.25)
    marks=[0.0]+[max(0,t-offset-start) for t in clock[1:]]
    duration=int((length-start-.15)*25)/25
    spans=list(zip(marks,marks[1:]+[duration]))
    (tmp/"pricing.srt").write_text(srt(spans,1,0),encoding="utf-8")
    style="FontName=Arial,FontSize=10,Alignment=2,MarginV=8,Outline=0,Shadow=0,PrimaryColour=&H00FFFFFF"
    filters=(f"[0:v]setsar=1[v0];[1:v]trim=start={start:.3f}:duration={duration:.3f},setpts=PTS-STARTPTS,"
             f"fps=25,setsar=1,pad=1280:816:0:0:color=0x142C32,subtitles=pricing.srt:force_style='{style}'[v1];"
             "[v0][v1]concat=n=2:v=1:a=0[v]")
    run("ffmpeg","-v","error","-y","-i",OLD/"walkthrough.mp4","-i",local,
        "-filter_complex",filters,"-map","[v]","-map","0:a:0","-af","apad","-shortest","-c:v","libx264",
        "-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-c:a","aac","-b:a","72k",
        "-movflags","+faststart",OUTPUT,cwd=tmp)
    previous=float(probe(OLD/"walkthrough.mp4")["format"]["duration"])
    prior_sub=(OLD/"captions.srt").read_text(encoding="utf-8").strip()
    (HERE/"captions.srt").write_bytes((prior_sub+"\n\n"+srt(spans,5,previous)).encode())
    timeline=[dict(scene=k,start=round(previous+a,3),end=round(previous+b,3)) for (a,b),(k,*_) in zip(spans,SCENES)]
    (HERE/"timeline.json").write_bytes((json.dumps(timeline,indent=2)+"\n").encode())
    return timeline


def frame(path,ts):
    raw=run("ffmpeg","-v","error","-ss",f"{ts:.3f}","-i",path,"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","-",capture=True)
    return Image.frombytes("RGB",(1280,816),raw)


def error(a,b):
    return sum(ImageStat.Stat(ImageChops.difference(a,b)).mean)/3


def verify(timeline,refs,states):
    meta=probe(OUTPUT)
    assert int(meta["format"]["size"])<50_000_000 and float(meta["format"]["duration"])<300
    assert {s["codec_name"] for s in meta["streams"]}=={"aac","h264"}
    run("ffmpeg","-v","error","-i",OUTPUT,"-f","null","-")
    previous_errors=[]
    for t in (5,15,25,36):
        delta=error(frame(OLD/"walkthrough.mp4",t),frame(OUTPUT,t))
        assert delta<4,(t,delta)
        previous_errors.append(round(delta,3))
    scenes={}
    for row in timeline:
        key=row["scene"]; thumb=frame(OUTPUT,(row["start"]+row["end"])/2)
        other="groups" if key in ("mentions","sixteen") else "mentions"
        measurement=[]
        for i,(box,expected) in enumerate(refs[key]):
            actual=thumb.crop(box); correct=error(actual,expected)
            assert correct<10,(key,i,correct)
            if i<2:
                wrong=error(actual,refs[other][i][1])
                assert wrong>correct+2,(key,i,correct,wrong)
            measurement.append(round(correct,3))
        scenes[key]=measurement
    return dict(file_sha256=sha256(OUTPUT.read_bytes()).hexdigest(),captions_sha256=sha256((HERE/"captions.srt").read_bytes()).hexdigest(),
                source_mp4_sha256=sha256((OLD/"walkthrough.mp4").read_bytes()).hexdigest(),ffprobe=meta,
                full_decode=True,prior_frame_rgb_mae=previous_errors,new_frame_rgb_mae=scenes,states=states)


if __name__=="__main__":
    verify_mode="--verify" in sys.argv
    with TemporaryDirectory(dir=HERE,prefix=".work-") as name:
        tmp=Path(name)
        video,clock,end,refs,states=capture_ui(tmp,not verify_mode)
        timeline=json.loads((HERE/"timeline.json").read_bytes()) if verify_mode else video_clip(tmp,video,clock,end)
        result=verify(timeline,refs,states)
    raw=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"verification.json"
    if verify_mode:
        expected=json.loads(file.read_bytes())
        assert all(result[k]==expected[k] for k in ("file_sha256","captions_sha256","source_mp4_sha256","ffprobe","full_decode","states"))
    else:
        file.write_bytes(raw)
    print(result["ffprobe"],result["new_frame_rgb_mae"],flush=True)
