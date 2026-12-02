"""Record two source-protection examples, verify SQL states and compare decoded video to a fresh browser."""
import argparse
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("rank_codec", HERE.parents[1] / "graph_memory_round79/video/record.py")
codec = module_from_spec(spec)
spec.loader.exec_module(codec)
codec.HERE = HERE
codec.CLIP = HERE / "walkthrough.mp4"
CAPTIONS = [
    ("endpoints", "F1 leads with fixed evidence and with all sources.\nDoes it lead in every world in between?"),
    ("counterexample", "Only G1 stays beside the fixed source.\nF2 leads with 21 units. F1 drops to third."),
    ("protect_leader", "Protect G0 for one extra mention.\nF1 now leads in both allowed worlds."),
    ("membership", "Protect G0 and G1 for four mentions.\nThe same three files appear with or without G2."),
    ("order", "Require the original order. Without G2,\nF3 wins the tie on last-mention keys, 30 to 29."),
    ("keep_g2", "Keep G2 in this world. F2 rises to second.\nG2 is optional, so the order can still change."),
    ("protect_order", "Protect all three groups for 31 mentions.\nThe original order holds in every allowed world."),
]
codec.SCENES = CAPTIONS
LEADER = "4-0fe638809695f65ec335-4"
SHORTLIST = "4-395fb137178f2bed1926-5"


@dataclass(frozen=True)
class Checkpoint:
    window: str
    contract: str
    protected: int
    retained: int
    price: int
    minimum: int
    failing: int
    allowed: int
    files: tuple
    scores: tuple


EXPECTED = {
    "endpoints": Checkpoint(LEADER, "leader", 0, 0, 0, 1, 1, 4, ("F1","F4","F5"), (7,7,7)),
    "counterexample": Checkpoint(LEADER, "leader", 0, 2, 0, 1, 1, 4, ("F2","F3","F1"), (21,21,13)),
    "protect_leader": Checkpoint(LEADER, "leader", 1, 1, 1, 1, 0, 2, ("F1","F4","F5"), (49,7,7)),
    "membership": Checkpoint(SHORTLIST, "set", 3, 3, 4, 4, 0, 2, ("F1","F3","F2"), (455,273,273)),
    "order": Checkpoint(SHORTLIST, "ordered", 3, 3, 4, 31, 1, 2, ("F1","F3","F2"), (455,273,273)),
    "keep_g2": Checkpoint(SHORTLIST, "ordered", 3, 7, 4, 31, 1, 2, ("F1","F2","F3"), (455,312,273)),
    "protect_order": Checkpoint(SHORTLIST, "ordered", 7, 7, 31, 31, 0, 1, ("F1","F2","F3"), (455,312,273)),
}


def action(page, key):
    if key == "counterexample":
        page.locator("#worst").click()
    elif key in ("protect_leader", "protect_order"):
        page.locator("#apply").click()
    elif key == "membership":
        page.locator("#list-scene").click()
    elif key == "order":
        page.select_option("#mode", "ordered")
    elif key == "keep_g2":
        page.locator('[data-group="2"][data-key="retained"]').check()


def checkpoint(page, key):
    expected = EXPECTED[key]
    query = {"id":expected.window, "mode":expected.contract, "protected":str(expected.protected),
             "retained":str(expected.retained), "price":"mentions"}
    page.wait_for_function(
        """args => {
            const params = new URL(document.querySelector('#raw').href).searchParams;
            return Object.entries(args).every(([k,v]) => params.get(k) === v);
        }""", arg=query)
    raw = page.request.get(page.locator("#raw").evaluate("a => a.href")).json()
    top = raw["current_rank"][:3]
    files = tuple(raw["aliases"][r["id"]] for r in top)
    scores = tuple(r["score"] for r in top)
    measured = Checkpoint(raw["id"], raw["mode"], raw["protected"], raw["retained"], raw["protection_price"],
                          raw["optimum"]["mentions"], raw["failures"], raw["compatible"], files, scores)
    assert measured == expected, (key, measured)
    assert tuple(page.locator("#ranking tr td:last-child b").all_text_contents()) == expected.files
    assert page.locator("#worlds button").count() == expected.allowed
    assert page.locator("#worlds button.bad").count() == expected.failing
    if key == "order":
        assert [r["last"] for r in top[1:]] == [30,29]
    return {**query, "files":list(files), "scores":list(scores), "archive_files":[r["id"] for r in top],
            "last_keys":[r["last"] for r in top], "optimum":raw["optimum"], "price_mentions":expected.price,
            "allowed":expected.allowed, "failing":expected.failing}


def capture(folder, recording):
    options = dict(record_video_dir=str(folder), record_video_size=codec.SIZE) if recording else {}
    timestamps, states, regions = [], {}, {}
    with subprocess.Popen([sys.executable, "-B", str(HERE.parent/"exhibit/serve.py"), "--port", "0"],
                          stdout=subprocess.PIPE, text=True) as server:
        try:
            url = server.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=True)
                try:
                    context = browser.new_context(viewport=codec.SIZE, screen=codec.SIZE, device_scale_factor=1, **options)
                    start = monotonic()
                    page = context.new_page()
                    page.goto(url+"/?lang=en")
                    for key,_ in CAPTIONS:
                        action(page,key)
                        states[key] = checkpoint(page,key)
                        page.evaluate("window.scrollTo(0, document.querySelector('.settings').offsetTop - 8)")
                        page.mouse.move(2,2)
                        ref = Image.open(BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
                        regions[key] = []
                        for selector in ("#verdict","#optimum","#world-mask","#ranking","#worlds"):
                            box = page.locator(selector).bounding_box()
                            edges = tuple(round(v) for v in (box["x"],box["y"],box["x"]+box["width"],box["y"]+box["height"]))
                            assert min(edges)>=0 and edges[2]<=codec.SIZE["width"] and edges[3]<=codec.SIZE["height"]
                            regions[key].append((edges,ref.crop(edges)))
                        timestamps.append(monotonic()-start)
                        if recording:
                            page.wait_for_timeout(5000)
                    end = monotonic()-start
                    video = page.video
                    context.close()
                    movie = video.path() if video else None
                finally:
                    browser.close()
        finally:
            server.terminate()
    return movie, timestamps, end, states, regions


def check_captions(frame):
    # Inspect rendered pixels in the separate subtitle band, including a margin on every side.
    band = frame.crop((0,740,1120,854)).convert("L").point(lambda x:255 if x>180 else 0)
    bounds = band.getbbox()
    assert bounds and bounds[0]>4 and bounds[1]>4 and bounds[2]<1116 and bounds[3]<111, bounds
    painted = [band.crop((0,y,1120,y+1)).getbbox() is not None for y in range(band.height)]
    starts = [i for i,v in enumerate(painted) if v and (i==0 or not painted[i-1])]
    assert len(starts)==2, starts
    return list(bounds)


def verify_frames(timeline, states, regions, save):
    meta = codec.check_media()
    assert len(timeline) == len(CAPTIONS) and timeline[0]["start"] == 0
    captions = (HERE / "captions.srt").read_text(encoding="utf-8").strip().split("\n\n")
    assert len(captions) == len(timeline)
    frame_errors, bounds = {}, {}
    for i,(row,(key,caption)) in enumerate(zip(timeline,CAPTIONS,strict=True)):
        assert row["scene"]==key and row["end"]-row["start"]>=4
        if i:
            assert row["start"]==timeline[i-1]["end"]
        assert captions[i].splitlines()==[str(i+1), codec.media.stamp(row["start"])+" --> "+codec.media.stamp(row["end"]),
                                          *caption.splitlines()]
        mid = (row["start"]+row["end"])/2
        raw = codec.media.run("ffmpeg","-v","error","-ss",f"{mid:.3f}","-i",codec.CLIP,"-frames:v","1",
                              "-f","rawvideo","-pix_fmt","rgb24","-",capture=True)
        frame = Image.frombytes("RGB",(1120,854),raw)
        frame_errors[key] = [round(codec.media.error(frame.crop(box),ref),3) for box,ref in regions[key]]
        assert max(frame_errors[key])<10, (key,frame_errors[key])
        bounds[key] = check_captions(frame)
        if key == "order":
            thumbnail = frame.resize((840,640),Image.Resampling.LANCZOS)
            if save:
                thumbnail.save(HERE/"poster.jpg",quality=89,optimize=True)
            else:
                with Image.open(HERE/"poster.jpg") as old:
                    assert codec.media.error(thumbnail,old.convert("RGB"))<3
    assert abs(float(meta["format"]["duration"])-timeline[-1]["end"])<0.05
    names = ("walkthrough.mp4","poster.jpg","captions.srt","timeline.json")
    return dict(ffprobe=meta, full_decode=True, crop_errors=frame_errors, caption_bounds=bounds, states=states,
                sha256={name:codec.digest(HERE/name) for name in names})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify",action="store_true",help="compare an existing recording with a fresh live browser")
    mode.add_argument("--quick",action="store_true",help="decode the whole clip and check artifact hashes")
    args = parser.parse_args()
    if args.quick:
        old = codec.read("verification.json")
        assert old["ffprobe"]==codec.check_media() and old["full_decode"]
        assert all(codec.digest(HERE/name)==value for name,value in old["sha256"].items())
        print("Full H.264 decode and four artifact hashes verified.")
        return
    with TemporaryDirectory(prefix="r81-video-") as temp:
        folder = Path(temp)
        movie, marks, end, states, regions = capture(folder,not args.verify)
        timeline = codec.read("timeline.json") if args.verify else codec.encode(folder,movie,marks,end)
        report = verify_frames(timeline,states,regions,not args.verify)
        if args.verify:
            old = codec.read("verification.json")
            for name in ("ffprobe","states","sha256","full_decode","caption_bounds"):
                assert old[name]==report[name], name
        else:
            codec.write("verification.json",report)
        print("Seven live states, 35 decoded browser crops, two caption lines per scene.", report["ffprobe"]["format"])


if __name__=="__main__":
    main()
