"""Capture the R82 SQLite exhibit in Edge and verify the answers, placement ledger and encoded frames."""
import argparse
import asyncio
from fractions import Fraction
import gzip
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from PIL import Image
from playwright.async_api import async_playwright
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
spec = spec_from_file_location("protection_video",HERE.parents[1]/"graph_memory_round81/video/record.py")
video = module_from_spec(spec)
sys.modules[spec.name] = video
spec.loader.exec_module(video)
codec = video.codec
CAPTIONS = [
    ("cache","Both histories returned A, B, C and kept the same two bits.\nThe next search asks about q4."),
    ("order","SQLite finds q4 on the left and no match on the right.\nOnly the right-hand history needs the old source restored."),
    ("four","With four bits, the fourth bit distinguishes the histories.\nBoth answers now need zero archive lookups."),
    ("rate","Four of eight equally likely probes still need a read.\nThe minimum lookup rate falls from 75% to 50%."),
    ("choice","In this recorded session, hindsight keeps group 0 at search 5.\nThe online plan releases it."),
    ("cost","Search 6 admits 28 mentions online and 2 with hindsight.\nThe session costs 489 online and 411 with hindsight."),
]
video.HERE = codec.HERE = HERE
video.CAPTIONS = codec.SCENES = CAPTIONS
codec.CLIP = HERE/"walkthrough.mp4"
TRACE = "4/56abc68dbaf41a44a4c0"


def ranking(events):
    scores,last = {},{}
    for i,paths in enumerate(events):
        for j,path in enumerate(paths):
            scores[path] = scores.get(path,0)+Fraction(1,len(paths))
            last[path] = i,-j
    return tuple(sorted(scores,key=lambda p:(scores[p],last[p]),reverse=True)[:3])


def validate_cards(page,stage):
    b = 2 if stage in ("cache","order") else 4
    assert page.locator("select[name=b]").input_value()==str(b) and page.locator("select[name=i]").input_value()=="3"
    percentage = str(100*(8-b)//8)+"%"
    assert page.locator("main > p:last-of-type b").inner_text()==percentage
    cards = []
    for j,art in enumerate(page.locator("article").all()):
        evidence = tuple(art.locator("details p").text_content().split(", "))
        bits = art.locator(".bits").inner_text()
        assert bits=="".join((str(int(f"q{i+1}" in evidence)) if i<b else "·") for i in range(8))
        assert art.locator("details").evaluate("d=>d.open")==(stage=="order")
        observed = tuple(art.locator(".path").inner_text().split(", "))
        common,search = ("A","B","C"),("A","B","q4")
        full = ranking([evidence,common,search])
        assert observed==full and ranking([evidence])==ranking([evidence,common])==common
        assert full==(("A","B","q4") if j==0 else common)
        restoration = set(full)!=set(ranking([common,search]))
        lookups = int(b==2)
        verdict = "Restore old source" if restoration else "Keep old source released"
        assert art.locator(":scope > p").nth(1).inner_text().splitlines()==[f"{lookups} archive SELECT",verdict]
        cards.append(dict(bits=bits,evidence=list(evidence),output=list(full),archive_selects=lookups,restore=restoration))
    assert len(cards)==2 and (cards[0]["bits"]==cards[1]["bits"])==(b==2)
    return dict(budget=b,probe="q4",uniform_lookup_rate=percentage,cards=cards)


def validate_trace(page,archive):
    assert page.locator("select[name=panel]").input_value()=="4" and TRACE in page.locator("footer").inner_text()
    steps = archive[TRACE]["policies"]["4"]
    rendered = page.locator("tbody tr").all()
    assert len(rendered)==len(steps)==11
    totals=[0,0]
    for i,(tr,record) in enumerate(zip(rendered,steps,strict=True),1):
        cells=[str(i)]
        for j,policy in enumerate(("Myopic","Offline")):
            mask,rent,admitted=record[policy]
            cells.append(", ".join(str(bit) for bit in range(mask.bit_length()) if mask & (1<<bit)))
            cells.append(f"{rent} + 4 × {admitted}")
            totals[j]+=rent+4*admitted
        assert tr.locator("td").all_inner_texts()==cells
    assert totals==[489,411] and [steps[5][p][2] for p in ("Myopic","Offline")]==[28,2]
    assert "489 online" in page.locator("main > p:last-of-type").inner_text()
    assert "411 with hindsight" in page.locator("main > p:last-of-type").inner_text()
    return dict(session=TRACE,searches=11,online=totals[0],hindsight=totals[1],
                fifth=[steps[4][p] for p in ("Myopic","Offline")],sixth=[steps[5][p] for p in ("Myopic","Offline")])


def action(page,stage):
    if stage=="order":
        for toggle in page.locator("summary").all():
            toggle.click()
    elif stage=="four":
        page.select_option("select[name=b]","4")
        page.get_by_role("button",name="Run both decisions").click()
        page.get_by_text("0 archive SELECT",exact=True).first.wait_for()
    elif stage=="choice":
        page.get_by_role("link",name="Recorded session").click()
        page.select_option("select[name=panel]","4")
        page.get_by_role("button",name="Show session").click()
        page.get_by_text("489 online",exact=True).wait_for()
    if stage in ("order","rate","cost"):
        page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
    else:
        page.evaluate("window.scrollTo(0,0)")
    page.mouse.move(2,2)


def crop_targets(stage):
    if stage in ("choice","cost"):
        return ["tbody tr:nth-child(5)","tbody tr:nth-child(6)",
                "main > p:last-of-type" if stage=="cost" else "h1"]
    selectors=["article:nth-of-type(1) .bits","article:nth-of-type(2) .bits","article:nth-of-type(1) .path",
               "article:nth-of-type(2) .path","article:nth-of-type(1) > p:nth-of-type(2)","article:nth-of-type(2) > p:nth-of-type(2)"]
    if stage=="order":
        selectors.extend(["article:nth-of-type(1) details p","article:nth-of-type(2) details p"])
    if stage=="rate":
        selectors.append("main > p:last-of-type")
    return selectors


def reference():
    archive = json.loads(gzip.decompress((ROUND/"retention/decisions.json.gz").read_bytes()))
    states,regions={},{}
    cmd=[sys.executable,"-B",str(ROUND/"exhibit/serve.py"),"--port","0"]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as server:
        try:
            base = server.stdout.readline().strip()
            assert base.startswith("http://127.0.0.1:")
            with sync_playwright() as pw:
                edge=pw.chromium.launch(channel="msedge",headless=True)
                try:
                    ctx=edge.new_context(viewport=codec.SIZE,screen=codec.SIZE,device_scale_factor=1)
                    page=ctx.new_page()
                    errors=[]
                    page.on("pageerror",lambda e:errors.append(str(e)))
                    page.goto(base)
                    for key,_ in CAPTIONS:
                        action(page,key)
                        states[key]=validate_trace(page,archive) if key in ("choice","cost") else validate_cards(page,key)
                        shot=Image.open(BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
                        regions[key]=[]
                        for css in crop_targets(key):
                            box=page.locator(css).bounding_box()
                            edges=tuple(round(n) for n in (box["x"],box["y"],box["x"]+box["width"],box["y"]+box["height"]))
                            assert min(edges)>=0 and edges[2]<=codec.SIZE["width"] and edges[3]<=codec.SIZE["height"],(key,css,edges)
                            regions[key].append((edges,shot.crop(edges)))
                    assert not errors,errors
                    ctx.close()
                finally:
                    edge.close()
        finally:
            server.terminate()
    return states,regions


async def film(temp):
    """Continuously sample actual browser viewport pixels while the controls are operated."""
    cmd=[sys.executable,"-B",str(ROUND/"exhibit/serve.py"),"--port","0"]
    changes,marks=[],[]
    samples=0
    done=False
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as server:
        try:
            base=server.stdout.readline().strip()
            async with async_playwright() as pw:
                edge=await pw.chromium.launch(channel="msedge",headless=True)
                try:
                    ctx=await edge.new_context(viewport=codec.SIZE,screen=codec.SIZE,device_scale_factor=1)
                    page=await ctx.new_page()
                    await page.goto(base)
                    first_frame=asyncio.Event()
                    start=monotonic()

                    async def sample():
                        nonlocal samples
                        previous=None
                        while not done:
                            tick=monotonic()
                            data=await page.screenshot(type="png",animations="allow")
                            samples+=1
                            if data!=previous:
                                name=f"viewport-{len(changes):04d}.png"
                                (temp/name).write_bytes(data)
                                changes.append((max(0,tick-start),name))
                                previous=data
                            first_frame.set()
                            await asyncio.sleep(max(0,.1-(monotonic()-tick)))

                    recording=asyncio.create_task(sample())
                    try:
                        await asyncio.wait_for(first_frame.wait(),timeout=15)
                        for key,_ in CAPTIONS:
                            if key=="order":
                                for toggle in await page.locator("summary").all():
                                    await toggle.click()
                                    await asyncio.sleep(.2)
                            elif key=="four":
                                await page.select_option("select[name=b]","4")
                                await asyncio.sleep(.3)
                                await page.get_by_role("button",name="Run both decisions").click()
                                await page.get_by_text("0 archive SELECT",exact=True).first.wait_for()
                            elif key=="choice":
                                await page.get_by_role("link",name="Recorded session").click()
                                await page.select_option("select[name=panel]","4")
                                await asyncio.sleep(.3)
                                await page.get_by_role("button",name="Show session").click()
                                await page.get_by_text("489 online",exact=True).wait_for()
                            position="document.documentElement.scrollHeight" if key in ("order","rate","cost") else "0"
                            await page.evaluate("window.scrollTo(0,"+position+")")
                            await page.mouse.move(2,2)
                            marks.append(monotonic()-start)
                            await asyncio.sleep(5.3)
                        end=monotonic()-start
                    finally:
                        done=True
                        await recording
                finally:
                    await edge.close()
        finally:
            server.terminate()
    assert samples>200 and len(changes)>=len(CAPTIONS)
    # Lossless intermediate. Consecutive identical sampled frames share one PNG and their real elapsed duration.
    movie=temp/"browser.mkv"
    command=["ffmpeg","-v","error","-y","-f","image2pipe","-framerate","25","-c:v","png","-i","pipe:0",
             "-c:v","ffv1","-pix_fmt","bgr0",str(movie)]
    with subprocess.Popen(command,stdin=subprocess.PIPE) as encoder:
        frames_written=0
        try:
            for i,(_,name) in enumerate(changes):
                until=changes[i+1][0] if i+1<len(changes) else end
                target=round(until*25)
                frame=(temp/name).read_bytes()
                for _ in range(frames_written,target):
                    encoder.stdin.write(frame)
                frames_written=target
        finally:
            encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Could not encode the captured viewport.")
    return movie,marks,end,dict(viewport_samples=samples,distinct_consecutive_frames=len(changes))


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--verify",action="store_true",help="verify the existing MP4 against a fresh browser session")
    mode.add_argument("--quick",action="store_true",help="full decode and media file hashes")
    args=cli.parse_args()
    if args.quick:
        report=codec.read("verification.json")
        assert report["full_decode"] and codec.check_media()==report["ffprobe"]
        assert all(codec.digest(HERE/path)==digest for path,digest in report["sha256"].items())
        print("Full H.264 decode and the four media/timing hashes verified.")
        return
    with TemporaryDirectory(prefix="r82-video-") as folder:
        temp=Path(folder)
        states,regions=reference()
        if args.verify:
            timeline=codec.read("timeline.json")
        else:
            source,marks,end,sampling=asyncio.run(film(temp))
            timeline=codec.encode(temp,source,marks,end)
        audit=video.verify_frames(timeline,states,regions,not args.verify)
        if args.verify:
            previous=codec.read("verification.json")
            for name in ("ffprobe","states","sha256","full_decode","caption_bounds"):
                assert previous[name]==audit[name],name
        else:
            audit["capture"]=sampling
            codec.write("verification.json",audit)
        print("Six live stages,",sum(map(len,regions.values())),"decoded crops.",audit["ffprobe"]["format"])


if __name__=="__main__":
    main()
