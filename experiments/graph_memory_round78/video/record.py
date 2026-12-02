"""Record and independently verify the R78 stream and diagnosis chapters in a real browser."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from PIL import Image
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"exhibit"))
from verify import temporary_site
spec=spec_from_file_location("r76media",HERE.parents[1]/"graph_memory_round76/video/record.py")
media=module_from_spec(spec)
spec.loader.exec_module(media)
CLIP=HERE/"walkthrough.mp4"
SCENES=[
 ("third","At search three, F5 already ranks second.\nThe operator keeps every historical search."),
 ("fourth","One new search changes the ranking. The index incorporates four file mentions.\nWithdrawing the first search returns F5 to rank two at cost four."),
 ("seventh","At the seventh search F5 ranks fifth. The cheapest withdrawal costs ten mentions.\nSQLite independently verifies the resulting rank."),
 ("conflict","Protect searches G1, G4 and G5 together. Rank two becomes unreachable.\nEvery pair drawn from this triple is compatible."),
 ("sixteen","Release G5. The remaining protections G1 and G4 admit a witness\nthat places F5 second for sixteen mentions."),
 ("eighteen","Release G1 instead. Keeping G4 and G5 costs eighteen mentions.\nBoth choices change just one protection. The resulting prices differ.")
]


def capture(folder, recording):
    options=dict(record_video_dir=str(folder),record_video_size=media.SIZE) if recording else {}
    refs, clock, states = {}, [], {}
    with temporary_site() as (_,url),sync_playwright() as pw:
        edge=Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
        browser=pw.chromium.launch(headless=True,executable_path=str(edge) if edge.exists() else None,
                                   args=['--force-device-scale-factor=1','--window-size=1280,816'])
        try:
            ctx=browser.new_context(viewport=media.SIZE,screen={'width':1280,'height':816},device_scale_factor=1,**options)
            t0=monotonic()
            page=ctx.new_page()
            for key,caption in SCENES:
                if key=="third":
                    page.goto(url+"/stream?stop=3")
                    page.get_by_text("Search 3 of 7",exact=True).wait_for()
                elif key in ("fourth","seventh"):
                    for stop in ([4] if key=="fourth" else [5,6,7]):
                        page.get_by_role("button",name="Next search").click()
                        page.get_by_text(f"Search {stop} of 7",exact=True).wait_for()
                elif key=="conflict":
                    page.get_by_role("link",name="Diagnose protections").click()
                    page.get_by_text("Incompatible protections",exact=True).wait_for()
                    page.get_by_text("G1, G4, G5",exact=True).wait_for()
                elif key in ("sixteen","eighteen"):
                    if key=="eighteen":
                        page.get_by_role("button",name="Select the three-way conflict").click()
                        page.get_by_text("Incompatible protections",exact=True).wait_for()
                    label="Release G5" if key=="sixteen" else "Release G1"
                    page.get_by_role("button",name=label,exact=True).click()
                    page.get_by_text("Rank 2 is feasible",exact=True).wait_for()
                if key in ("third","fourth","seventh"):
                    sels=["#position","#answer","tr.target"]
                    assert "minimum cost "+str({"third":0,"fourth":4,"seventh":10}[key])+" file mentions" in page.locator("#answer").inner_text()
                else:
                    sels=["#status","#result p","#choices"]
                    if key!="conflict":
                        price=16 if key=="sixteen" else 18
                        assert f"{price} file mentions" in page.locator("#result p").inner_text()
                assert page.locator("tr.target").inner_text().split()[1]=="F5"
                shot=Image.open(BytesIO(page.screenshot())).convert("RGB")
                regions=[]
                for name in sels:
                    box=page.locator(name).bounding_box()
                    x,y=round(box["x"]),round(box["y"])
                    bounds=(x,y,x+round(box["width"]),y+round(box["height"]))
                    regions.append((bounds,shot.crop(bounds)))
                refs[key]=regions
                states[key]=[page.locator(name).inner_text() for name in sels]
                clock.append(monotonic()-t0)
                if recording:
                    page.wait_for_timeout(5400)
            end=monotonic()-t0
            mediafile=page.video
            ctx.close()
            movie=mediafile.path() if mediafile else None
        finally:
            browser.close()
    return movie,clock,end,refs,states


def timestamp(t):
    ms=round(t*1000)
    sec,ms=divmod(ms,1000)
    minutes,sec=divmod(sec,60)
    hours,minutes=divmod(minutes,60)
    return f"{hours:02}:{minutes:02}:{sec:02},{ms:03}"


def encode(folder,movie,clock,end):
    length=float(media.probe(movie)['format']['duration'])
    offset=end-length
    start=max(0,clock[0]-offset+.16)
    duration=int((length-start-.16)*25)/25
    assert duration>25
    marks=[0.0]+[round((t-offset-start)*25)/25 for t in clock[1:]]
    spans=list(zip(marks,marks[1:]+[duration]))
    timeline=[dict(scene=k,start=a,end=b) for (a,b),(k,_) in zip(spans,SCENES)]
    srt="\n\n".join(f"{i}\n{timestamp(a)} --> {timestamp(b)}\n{caption}" for i,((a,b),(_,caption)) in enumerate(zip(spans,SCENES),1))+"\n"
    (folder/"captions.srt").write_bytes(srt.encode())
    (HERE/"captions.srt").write_bytes(srt.encode())
    style="FontName=Arial,FontSize=12,Alignment=2,MarginV=8,Outline=0,Shadow=0,PrimaryColour=&H00FFFFFF"
    filters=f"fps=25,setsar=1,pad=1280:816:0:0:color=0x142C32,subtitles=captions.srt:force_style='{style}'"
    media.run("ffmpeg","-v","error","-y","-ss",f"{start:.3f}","-i",movie,"-t",f"{duration:.3f}",
              "-vf",filters,"-an","-c:v","libx264","-pix_fmt","yuv420p","-preset","veryfast",
              "-crf","17","-movflags","+faststart",CLIP,cwd=folder)
    (HERE/"timeline.json").write_bytes((json.dumps(timeline,indent=2)+"\n").encode())
    return timeline


def verify(timeline,refs,states):
    meta=media.probe(CLIP)
    assert int(meta["format"]["size"])<50_000_000 and 25<float(meta["format"]["duration"])<300
    assert [s["codec_name"] for s in meta["streams"]]==["h264"]
    media.run("ffmpeg","-v","error","-i",CLIP,"-f","null","-")
    errors={}
    for row in timeline:
        key=row["scene"]
        frame=media.frame(CLIP,(row["start"]+row["end"])/2)
        values=[round(media.error(frame.crop(box),reference),3) for box,reference in refs[key]]
        assert max(values)<10,(key,values)
        errors[key]=values
    return dict(sha256=sha256(CLIP.read_bytes()).hexdigest(),captions_sha256=sha256((HERE/"captions.srt").read_bytes()).hexdigest(),
                ffprobe=meta,states=states,frame_errors=errors,full_decode=True)


if __name__=="__main__":
    verifying="--verify" in sys.argv
    with TemporaryDirectory(dir=HERE,prefix=".work-") as folder:
        folder=Path(folder)
        movie,clock,end,refs,states=capture(folder,not verifying)
        timeline=json.loads((HERE/"timeline.json").read_bytes()) if verifying else encode(folder,movie,clock,end)
        result=verify(timeline,refs,states)
    path=HERE/"verification.json"
    if verifying:
        archived=json.loads(path.read_bytes())
        assert all(result[k]==archived[k] for k in ("sha256","captions_sha256","ffprobe","states","full_decode"))
    else:
        path.write_bytes((json.dumps(result,sort_keys=True,indent=2)+"\n").encode())
    print(result["ffprobe"],result["frame_errors"])
