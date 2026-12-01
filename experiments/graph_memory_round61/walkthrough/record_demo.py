"""Record the English R61 inspector and compare decoded frames and voice against fresh captures."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
APP = HERE.parent / "frontier_cache"
PAGE = APP / "demo-en.html"
MEDIA = EXP / "graph_memory_round55" / "demo_video"
sys.path.insert(0,str(MEDIA))
import record as media
from capture import POINTER

LOCAL = "The client can return the exact top eight from memory."
REMOTE = "The client must ask the server for fresh boundary scores."


def film(work, examples):
    errors, requests, receipts, shots = [], [], [], {}
    with sync_playwright() as pw, closing(pw.chromium.launch(channel="msedge",headless=True)) as browser:
        page=browser.new_page(viewport={"width":media.WIDTH,"height":media.HEIGHT},device_scale_factor=1,
                              reduced_motion="reduce",offline=True)
        page.add_init_script("("+POINTER+")()")
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: requests.append(r.url) if r.url.startswith(("https:","http:")) else None)
        page.goto(PAGE.as_uri())
        assert page.locator("html").get_attribute("lang")=="en"

        def snap(key, focus, top=False):
            loc=page.locator(focus)
            if top:
                page.evaluate("window.scrollTo(0,0)")
                page.mouse.move(1100,100)
            else:
                loc.evaluate("e => e.scrollIntoView({block:'center',behavior:'instant'})")
                loc.hover()
            filename=f"{key}-{len(shots.setdefault(key,[]))}.png"
            page.screenshot(path=work/filename,animations="disabled")
            shots[key].append(filename)

        def check(key,index,decision):
            example=examples[index]
            expect(page.locator("#path")).to_have_text(example["path"])
            expect(page.locator("#decision")).to_have_text(decision)
            expect(page.locator("#observed")).to_contain_text(f"transferred {example['request_bytes']+example['reply_bytes']} bytes.")
            rank=" ".join(f"({a}, {b})" for a,b in example["rank"])
            expect(page.locator("#rank")).to_have_text(rank)
            table=page.locator("#players tr").all_inner_texts()
            receipts.append(dict(scene=key,step=example["append_prefix"],decision=decision,
                                 recorded_bytes=example["request_bytes"]+example["reply_bytes"],
                                 displayed_rows=table,rank=rank))

        snap("intro","h1",top=True)
        check("intro",1,LOCAL)
        snap("strict","#case",top=True)
        page.locator("#case").select_option(index=0)
        check("strict",0,LOCAL)
        expect(page.locator("#change")).to_be_hidden()
        snap("strict","#players")
        snap("tie","#case")
        page.locator("#case").select_option(index=1)
        check("tie",1,LOCAL)
        expect(page.locator("#priority")).to_have_value("2")
        snap("tie","#players")
        snap("change","#priority")
        page.locator("#priority").fill("3")
        check("change",1,REMOTE)
        snap("change","#decision")
        snap("refresh","#case")
        page.locator("#case").select_option(index=2)
        check("refresh",2,REMOTE)
        page.locator("summary").click()
        expect(page.locator("#rank")).to_be_visible()
        snap("refresh","#rank")
        assert not errors and not requests
    return {"rendered_frames":shots,"focus_bounds":{}},receipts


def manifest_inputs():
    parts=[PAGE,APP/"demo.html",APP/"examples.json",HERE/"scenes.json",HERE/"record_demo.py",
           *(MEDIA/x for x in ("record.py","capture.py","speak.ps1"))]
    return {p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest() for p in parts}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    file=HERE/"verification.json"
    previous=json.loads(file.read_bytes()) if args.verify else {}
    hashes=manifest_inputs()
    examples=json.loads((APP/"examples.json").read_bytes())
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    with TemporaryDirectory(dir=HERE,prefix="capture-") as tmp:
        work=Path(tmp)
        states,receipts=film(work,examples)
        voice,lengths=media.voice(work,scenes)
        if args.verify:
            assert previous["input_sha256"]==hashes and previous["ui"]==receipts and previous["voice"]==voice
            timeline=previous["timeline"]
            assert lengths==[e["frames"] for e in timeline]
            for key,chapter,line in scenes:
                media.artwork(work,states["rendered_frames"][key][-1],chapter,line,"final-"+key+".png")
        else:
            timeline=media.compose(work,HERE,states,scenes,lengths)
        proof=media.verify_media(work,HERE,timeline)
        duration=float(proof["ffprobe"]["format"]["duration"])
        assert 45<=duration<=75 and len(proof["verified_scenes"])==len(scenes)==5
        if args.verify:
            assert all(proof[k]==previous[k] for k in ("file_sha256","captions_sha256","ffprobe"))
        else:
            proof.update(input_sha256=hashes,ui=receipts,voice=voice,timeline=timeline,
                         external_page_requests=0,live_llm_calls=0)
            file.write_text(json.dumps(proof,indent=2)+"\n",encoding="utf-8")
    print(f"PASS: {duration:.2f} seconds, {proof['ffprobe']['format']['size']} bytes, five verified scenes, {voice}")


if __name__=="__main__":
    main()
