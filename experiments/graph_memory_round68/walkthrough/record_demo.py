"""Record the audited offline replay in Chromium and verify each encoded scene and audio segment."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
HTML=HERE.parent/"demo/search-event-memory.html"
SHARED=HERE.parents[1]/"graph_memory_round55/demo_video"
sys.path.insert(0,str(SHARED))
import record as media
from capture import POINTER


def capture(work):
    frames,screen_states={},{}
    errors,requests=[],[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        page=browser.new_context(viewport={"width":media.WIDTH,"height":media.HEIGHT},
                                 offline=True,reduced_motion="reduce").new_page()
        page.add_init_script("("+POINTER+")()")
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda req: requests.append(req.url))
        page.goto(HTML.as_uri())
        assert page.locator("#state option").count()==528
        def snap(key,selector,y):
            focus=page.locator(selector).first
            focus.evaluate("(e,y)=>scrollBy(0,e.getBoundingClientRect().top-y)",y)
            box=focus.bounding_box()
            assert box and 0<=box["y"]<media.HEIGHT
            page.mouse.move(box["x"]+min(9,box["width"]/2),box["y"]+min(9,box["height"]/2),steps=8)
            path=key+".png"
            page.screenshot(path=work/path,animations="disabled")
            frames[key]=[path]
            full=page.locator("#full-ranks").inner_text()
            assert full==page.locator("#compact-ranks").inner_text()
            screen_states[key]=dict(full=full,cheap=page.locator("#cheap-ranks").inner_text(),
                                   case=page.locator("#state").input_value(),rule=page.locator("#rule").input_value(),
                                   counts=page.locator("#counts").inner_text())
            return full
        page.get_by_role("button",name="Hidden candidate").click()
        box65=page.locator("#events input[value='65']")
        box65.uncheck()
        snap("initial","h1",18)
        box65.check()
        assert snap("withdraw","#full-ranks",420)=="1 → 129 → 130"
        assert screen_states["withdraw"]["cheap"]=="1 → 129 → 2"
        page.get_by_role("button",name="Restored search").click()
        page.locator("#rule").select_option("drop")
        assert snap("empty","#rule",104)=="1 → 2 → 27"
        page.locator("#rule").select_option("refill")
        assert snap("refill","#full-ranks",380)=="1 → 53 → 134"
        restored=page.locator("#evidence tr").filter(has_text="Restored")
        assert restored.first.locator("td").first.inner_text()=="39"
        snap("source","#evidence",180)
        page.get_by_role("button",name="Shared evidence").click()
        assert snap("shared","#full-ranks",310)=="1 → 4947 → 5263"
        assert screen_states["shared"]["cheap"]=="1 → 5263 → 2"
        assert not errors and requests==[HTML.as_uri()]
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),screen_states


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    saved=HERE/"verification.json"
    old=json.loads(saved.read_bytes()) if args.verify else {}
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    with TemporaryDirectory(prefix="record-",dir=HERE) as name:
        work=Path(name)
        captured,states=capture(work)
        voice,spans=media.voice(work,scenes)
        if args.verify:
            timeline=old["timeline"]
            assert states==old["ui"] and spans==[t["frames"] for t in timeline]
            for key,chapter,line in scenes:
                media.artwork(work,captured["rendered_frames"][key][0],chapter,line,"final-"+key+".png")
        else:
            timeline=media.compose(work,HERE,captured,scenes,spans)
        proof=media.verify_media(work,HERE,timeline)
        proof.update(ui=states,voice=voice,timeline=timeline,html_sha256=sha256(HTML.read_bytes()).hexdigest())
        if args.verify:
            for field in ("file_sha256","captions_sha256","ffprobe","ui","voice","html_sha256"):
                assert proof[field]==old[field]
        else:
            saved.write_bytes((json.dumps(proof,indent=2,ensure_ascii=False)+"\n").encode())
    print(proof["ffprobe"]["format"],len(proof["verified_scenes"]),"verified scenes")


if __name__=="__main__":
    main()
