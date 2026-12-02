"""Record the two SQLite exhibits and verify their live states against four video frames."""
import argparse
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
spec = spec_from_file_location("rank_video", HERE.parents[1] / "graph_memory_round79/video/record.py")
codec = module_from_spec(spec)
spec.loader.exec_module(codec)
codec.HERE = HERE
codec.CLIP = HERE / "walkthrough.mp4"
codec.SCENES = [
    ("initial", "Five searches rank F18 first and F6 third.\nWhich groups must be removed for F6 to pass F18?"),
    ("overtake", "Withdraw G1 and G2. F6 rises to second.\nF18 falls to 17th and F32 takes first place."),
    ("groups", "In Claude Code, G1 is the only one-group solution.\nIt costs 20 mentions. SQLite checks all eight masks."),
    ("mentions", "Now minimize lost mentions. G0 and G2 cost 16.\nF2 passes F24. Two groups cost less than one."),
]
EXPECTED = {
    "initial": (0, 2, 6, 18, 3, 1, 18, 16, False),
    "overtake": (6, 2, 6, 18, 2, 17, 32, 16, True),
    "groups": (2, 1, 239326631330592, 4154114505752537, None, None, None, 8, True),
    "mentions": (5, 16, 239326631330592, 4154114505752537, 2, 4, None, 8, True),
}


def capture(folder, recording):
    options = dict(record_video_dir=str(folder), record_video_size=codec.SIZE) if recording else {}
    receipts, regions, marks = {}, {}, []
    with subprocess.Popen([sys.executable, "-B", str(HERE.parent / "exhibit/serve.py"), "--port", "0"],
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
                    page.goto(url.rstrip("/") + "/?lang=en")
                    for key, _caption in codec.SCENES:
                        if key == "groups":
                            page.locator("#example-price").click()
                            page.get_by_text("1 group · G1", exact=True).wait_for()
                        if key == "mentions":
                            page.select_option("#objective", "mentions")
                            page.get_by_text("16 mentions · G0, G2", exact=True).wait_for()
                        if key != "initial":
                            page.locator("#apply").click()
                        mask, minimum, rival, leader, rival_rank, leader_rank, winner, worlds, ahead = EXPECTED[key]
                        page.wait_for_function(
                            "mask => document.querySelector('#mask').textContent.startsWith('Withdrawal mask ' + mask + ' ·')",
                            arg=mask)
                        raw_url = page.locator("#raw").get_attribute("href")
                        state = page.request.get(url.rstrip("/") + raw_url).json()
                        order = {row["file"]: row["rank"] for row in state["after"]}
                        assert (state["mask"], state["minimum"], state["rival"], state["leader"],
                                state["verified_worlds"], state["ahead"]) == (mask, minimum, rival, leader, worlds, ahead)
                        assert rival_rank is None or order[rival] == rival_rank
                        assert leader_rank is None or order[leader] == leader_rank
                        assert winner is None or state["after"][0]["file"] == winner
                        if key in ("groups", "mentions"):
                            assert state["current_price"] == (20 if key == "groups" else 16)
                            assert state["min_price_at_min_count"] == 20
                            if key == "mentions":
                                assert "F3 " in page.locator("#top").inner_text()
                        receipts[key] = dict(window=state["id"], objective=state["objective"], mask=mask,
                                             minimum=minimum, cost=state["current_price"], verified_worlds=worlds,
                                             rival=rival, leader=leader, rival_rank=order[rival],
                                             leader_rank=order.get(leader), winner=state["after"][0]["file"])
                        page.evaluate("window.scrollTo(0, document.querySelector('.selectors').offsetTop - 8)")
                        page.mouse.move(3, 3)
                        photo = Image.open(BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
                        regions[key] = []
                        for selector in ("#minimum", "#verdict", "#top"):
                            box = page.locator(selector).bounding_box()
                            coords = tuple(round(v) for v in (box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"]))
                            assert min(coords) >= 0 and coords[2] <= codec.SIZE["width"] and coords[3] <= codec.SIZE["height"]
                            regions[key].append((coords, photo.crop(coords)))
                        marks.append(monotonic() - start)
                        if recording:
                            page.wait_for_timeout(5800)
                    end = monotonic() - start
                    video = page.video
                    context.close()
                    movie = video.path() if video else None
                finally:
                    browser.close()
        finally:
            server.terminate()
    return movie, marks, end, regions, receipts



def caption_bounds(timeline):
    """Check that the two caption lines fit within the separate dark band in each scene."""
    result = {}
    for scene in timeline:
        time = (scene["start"] + scene["end"]) / 2
        pixels = codec.media.run("ffmpeg", "-v", "error", "-ss", f"{time:.3f}", "-i", codec.CLIP,
                                 "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-", capture=True)
        frame = Image.frombytes("RGB", (1120, 854), pixels)
        band = frame.crop((0, 740, 1120, 854)).convert("L").point(lambda x: 255 if x > 180 else 0)
        bounds = band.getbbox()
        assert bounds and bounds[0] > 4 and bounds[1] > 4 and bounds[2] < 1116 and bounds[3] < 111, (scene, bounds)
        result[scene["scene"]] = list(bounds)
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if args.quick:
        receipt = codec.read("verification.json")
        assert codec.check_media() == receipt["ffprobe"] and receipt["full_decode"]
        assert all(codec.digest(HERE / name) == sig for name, sig in receipt["sha256"].items())
        print("Decoded the complete clip and verified all four media files.")
        return
    with TemporaryDirectory(dir=HERE, prefix=".capture-") as work:
        folder = Path(work)
        movie, marks, end, regions, states = capture(folder, not args.verify)
        timeline = codec.read("timeline.json") if args.verify else codec.encode(folder, movie, marks, end)
        result = codec.verify(timeline, states, regions, not args.verify)
        result["caption_bounds"] = caption_bounds(timeline)
        if args.verify:
            previous = codec.read("verification.json")
            assert all(result[k] == previous[k] for k in ("ffprobe", "states", "sha256", "full_decode", "caption_bounds"))
        else:
            codec.write("verification.json", result)
        print(result["ffprobe"], result["crop_errors"])


if __name__ == "__main__":
    main()
