"""Capture the released R64 SQLite application through its real, loopback-only browser UI."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
DEMO = HERE.parent / "demo"
BASE = EXP / "graph_memory_round55/demo_video"
sys.path.insert(0, str(BASE))
import record as media
from capture import POINTER
sys.path.insert(0, str(DEMO))
from check_ui import START, TARGET, mutate, serve

ARCHIVE = DEMO / "graph-memory-demo.zip"
PIN = "26455d598125557654de847e92e7c170205573d43f74ffc7ee8aa8d8e139a08d"


def capture(work):
    assert sha256(ARCHIVE.read_bytes()).hexdigest() == PIN
    bundle = work / "demo"
    with ZipFile(ARCHIVE) as archive:
        archive.extractall(bundle)
    receipts, frames, requests, errors = [], {}, [], []
    with serve(bundle) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        version = browser.version
        page = browser.new_page(viewport={"width": media.WIDTH, "height": media.HEIGHT},
                                device_scale_factor=1, reduced_motion="reduce")
        page.add_init_script("(" + POINTER + ")()")
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        page.goto(url)
        page.wait_for_function("(id) => document.body.dataset.loaded === id", arg=START)
        assert page.locator("#query option").count() == 345
        page.add_style_tag(content="[data-filmed] td {background:#fff0c2;box-shadow:inset 0 1px #b67a24,inset 0 -1px #b67a24}")
        row = page.locator("#rank tr").filter(has_text=TARGET)
        button = page.get_by_role("checkbox", name="Use d8c56b0253")
        event = page.locator("#events .event").filter(has=button)

        def snap(key, focus, y=335, x=20):
            focus.evaluate("(e,y)=>scrollBy(0,e.getBoundingClientRect().top-y)", y)
            box = focus.bounding_box()
            assert box and 0 <= box["y"] + box["height"]/2 < media.HEIGHT
            page.mouse.move(box["x"]+min(x,box["width"]-2), box["y"] + min(12,box["height"]/2), steps=6)
            name = f"{key}-{len(frames.setdefault(key,[]))}.png"
            page.screenshot(path=work/name, animations="disabled")
            frames[key].append(name)

        def ranked(key, data, n):
            assert not page.locator("#gold").is_checked() and "evaluation" not in data
            original = data["paths"].index(TARGET)
            assert original == 15 and len(set(data["order"])) == 20
            assert data["order"].index(original) + 1 == n
            assert [int(row.locator("td").nth(i).inner_text()) for i in (0,2)] == [n,16]
            row.evaluate("e=>e.dataset.filmed='true'")
            receipts.append(dict(scene=key, mode=page.locator("#mode").input_value(), case=START,
                                 target=TARGET, original=16, rank=n, candidate_count=len(data["order"]),
                                 order=data["order"], revoked=data["revoked"], gold_used=False))
            snap(key,row, max(180, 445-17*(n-1)), x=20)

        data = mutate(page,lambda:page.select_option("#mode","native"))
        snap("intro",page.locator("h1"),80,35)
        ranked("native",data,16)
        for key, mode, n in (("path","path",9),("history","history",3),("combined","path_history",1)):
            data = mutate(page, lambda:page.select_option("#mode",mode))
            ranked(key,data,n)
        event.locator("summary").click()
        assert TARGET in event.locator("ul").inner_text()
        assert button.is_checked()
        snap("source",event.locator("summary"),248)
        receipts.append(dict(scene="source", sha=button.input_value(), participating=event.locator("li").all_text_contents()))
        data = mutate(page,button.uncheck)
        assert len(data["revoked"]) == 1 and data["revoked"][0].startswith("d8c56b0253")
        snap("withdraw",button,235)
        ranked("withdraw",data,9)
        page.get_by_role("link",name="SQLite updates").click()
        page.wait_for_function("() => document.querySelectorAll('#rankings tr').length === 8")
        slider = page.locator("#advance")
        assert slider.input_value() == "0"
        for key, count in (("fresh",0),("expired",8)):
            if count:
                slider.fill(str(count))
                page.wait_for_function("(n)=>document.querySelectorAll('#history summary.modeled').length===n",arg=count)
            scores = list(map(int,page.locator("#rankings tr td:nth-child(3)").all_text_contents()))
            payload = page.locator("#payload").text_content()
            project = page.locator("#commit").text_content()
            assert "w3lib" in project
            assert len(scores) == 8 and (max(scores)>0 if count==0 else set(scores)=={0} and payload=="(empty)")
            receipts.append(dict(scene=key, source=project, anchor=page.locator("#anchor").text_content(),
                                 age=count, scores=scores, packed_map=payload))
            snap(key,slider,195 if not count else 95)
        assert not errors,errors
        assert all(u.startswith(url) for u in requests), requests
        paths = sorted(set(urlparse(u).path for u in requests))
        assert {"/state","/cases","/age"}.issubset(paths),paths
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),dict(browser=version,archive_sha256=PIN,states=receipts,
              highlight="Recording overlay tracks the focal row, amber pointer indicates actual mouse position.",
              local_request_paths=paths,external_requests=0,page_errors=errors)


def fingerprints():
    src = [HERE/"record_demo.py", HERE/"scenes.json", DEMO/"check_ui.py"]
    src.extend(BASE/f for f in ("record.py","capture.py","speak.ps1"))
    return {f.relative_to(EXP).as_posix():sha256(f.read_bytes().replace(b"\r\n",b"\n")).hexdigest() for f in src}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true",help="Reopen the release and verify the existing recording.")
    args = parser.parse_args()
    saved = HERE/"verification.json"
    previous = json.loads(saved.read_bytes()) if args.verify else {}
    scenes = json.loads((HERE/"scenes.json").read_bytes())
    with TemporaryDirectory(prefix="capture-",dir=HERE) as name:
        work = Path(name)
        captured, ui = capture(work)
        voice, spans = media.voice(work,scenes)
        if args.verify:
            assert ui==previous["ui"] and fingerprints()==previous["inputs"] and voice==previous["voice"]
            timeline=previous["timeline"]
            assert spans==[s["frames"] for s in timeline]
            for key, chapter, line in scenes:
                media.artwork(work,captured["rendered_frames"][key][-1],chapter,line,"final-"+key+".png")
        else:
            # Dense path tables need a higher quality encode to preserve antialiased glyphs.
            codec_command = media.run
            def encode(*args):
                args = list(args)
                if "-crf" in args:
                    args[args.index("-crf")+1] = "13"
                return codec_command(*args)
            media.run = encode
            try:
                timeline=media.compose(work,HERE,captured,scenes,spans)
            finally:
                media.run = codec_command
        proof = media.verify_media(work,HERE,timeline)
        size=int(proof["ffprobe"]["format"]["size"])
        assert size < 5_000_000 and len(proof["verified_scenes"])==len(scenes)==9
        if args.verify:
            assert all(proof[k]==previous[k] for k in ("file_sha256","captions_sha256","ffprobe"))
        else:
            proof.update(ui=ui, inputs=fingerprints(), voice=voice, timeline=timeline)
            saved.write_bytes((json.dumps(proof,ensure_ascii=False,indent=2)+"\n").encode())
    print(f"PASS: {proof['ffprobe']['format']['duration']} s, {size:,} bytes, nine decoded scenes.")


if __name__ == "__main__":
    main()
