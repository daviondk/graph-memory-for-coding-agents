"""Capture the offline inspector's controls and validate every scene against real SQLite replies."""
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
APP = HERE.parent/"demo"
BASE = EXP/"graph_memory_round55/demo_video"
sys.path.insert(0,str(BASE))
import record as media
from capture import POINTER
sys.path.insert(0,str(APP))
from replay import endpoint, run

PAGE = APP/"index.html"


def receipts():
    fixtures = json.loads((APP/"cases.json").read_bytes())
    out = {}
    for case_id,p in [(1,None),(2,None),(2,2)]:
        case = fixtures[case_id-1]
        with endpoint(case_id,APP/"examples.sqlite") as ex:
            ref = run(case,p,ex,True)
        out[(case_id,ref["priority"])] = (case,ref)
    return out


def capture(work, refs):
    images = {}
    ui = []
    actions = []
    errors = []
    network = []
    with sync_playwright() as pw, closing(pw.chromium.launch(channel="msedge",headless=True)) as browser:
        page = browser.new_page(viewport={"width":media.WIDTH,"height":media.HEIGHT},
                                device_scale_factor=1,offline=True,reduced_motion="reduce")
        page.add_init_script("("+POINTER+")()")
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: network.append(r.url) if r.url.startswith(("http:","https:")) else None)
        page.goto(PAGE.as_uri())
        expect(page.locator("html")).to_have_attribute("lang","en")

        def snap(key):
            frame = f"{key}-{len(images.setdefault(key,[]))}.png"
            page.screenshot(path=work/frame,animations="disabled")
            images[key].append(frame)

        def aim(key,selector,y):
            node = page.locator(selector)
            node.evaluate("(el,y)=>window.scrollBy(0,el.getBoundingClientRect().top-y)",y)
            box = node.bounding_box()
            page.mouse.move(box["x"]+min(box["width"]*.72,115),box["y"]+box["height"]*.48,steps=6)
            snap(key)

        def check(key,index,p):
            case, ref = refs[index,p]
            expect(page.locator("#project")).to_have_text(case["repo"])
            expect(page.locator("#priority")).to_have_value(str(p))
            expect(page.locator("#mode")).to_have_text("Recorded replay" if ref["mode"]=="recorded" else "Counterfactual priority")
            ask = page.locator("#affected tr").evaluate_all(
                "(rs)=>rs.filter(r=>r.querySelector('.asked')).map(r=>Number(r.dataset.id)).sort((a,b)=>a-b)")
            actual = page.locator("#rank tr").evaluate_all(
                "(rs)=>rs.map(r=>[Number(r.dataset.id),Number(r.dataset.score)])")
            assert ask==ref["targets"] and actual==ref["rank"]
            assert page.locator("#req").text_content()==(ref["request"] or "No request")
            assert page.locator("#res").text_content()==(ref["reply"] or "No response")
            expect(page.locator("#wire")).to_have_text(f"{ref['wire']} B")
            expect(page.locator("#bytes")).to_have_text(f"{ref['sql'].get('posting_bytes',0)} B")
            expect(page.locator("#compwire")).to_have_text(f"complete frontier {ref['full_comparison']['wire']} B")
            full_sql = ref["full_comparison"]["sql"]
            expect(page.locator("#compbytes")).to_have_text(f"complete frontier {full_sql['posting_bytes']+full_sql['body_bytes']} B")
            ui.append(dict(scene=key,case=index,ref=ref["mode"],priority=p,graph_prefix=ref["prefix"],
                           decision=page.locator("#action").inner_text(),limited_wire=ref["wire"],
                           full_wire=ref["full_comparison"]["wire"],req=ref["request"],reply=ref["reply"],
                           sql=ref["sql"],full_sql=full_sql,targets=ask,rank=actual))

        page.mouse.move(1090,60)
        snap("intro"); check("intro",1,5)
        aim("rank","#affected tr[data-id='43']",240)
        aim("rank","#rank tr[data-id='43']",475)
        check("rank",1,5)
        aim("transfer","#targets",235)
        aim("transfer","#wire",210)
        aim("transfer","#compbytes",240)
        check("transfer",1,5)
        aim("local","nav button[data-key='2']",52)
        page.locator("nav button[data-key='2']").click()
        actions.append("Select Certify a local answer")
        snap("local")
        aim("local","#wire",230)
        check("local",2,0)
        aim("priority","#priority",160)
        slider = page.locator("#priority")
        slider.focus()
        slider.press("ArrowRight")
        actions.append("Raise tie priority to one")
        snap("priority")
        slider.press("ArrowRight")
        actions.append("Raise tie priority to two")
        snap("priority")
        aim("priority","#affected tr[data-id='51']",445)
        check("priority",2,2)
        aim("packet","summary",555)
        page.locator("summary").click()
        actions.append("Open exchange and source")
        snap("packet")
        aim("packet","#req",280)
        check("packet",2,2)
        assert not errors and not network
    return dict(rendered_frames=images,focus_bounds={}),dict(states=ui,actions=actions,external_requests=network)


def inputs():
    files = [PAGE, APP/"cases.json",APP/"examples.sqlite",APP/"replay.py",HERE/"scenes.json",HERE/"record_demo.py",
             *(BASE/n for n in ("record.py","capture.py","speak.ps1"))]
    return {f.relative_to(EXP).as_posix():sha256(f.read_bytes() if f.suffix==".sqlite" else
            f.read_bytes().replace(b"\r\n",b"\n")).hexdigest() for f in files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    saved = HERE/"verification.json"
    previous = json.loads(saved.read_bytes()) if args.verify else {}
    scenes = json.loads((HERE/"scenes.json").read_bytes())
    deps = inputs()
    with TemporaryDirectory(prefix="capture-",dir=HERE) as td:
        tmp = Path(td)
        frames, behavior = capture(tmp,receipts())
        voice, spans = media.voice(tmp,scenes)
        if args.verify:
            assert deps==previous["inputs"] and behavior==previous["ui"] and voice==previous["voice"]
            timeline=previous["timeline"]
            assert spans==[s["frames"] for s in timeline]
            for key,chapter,line in scenes:
                media.artwork(tmp,frames["rendered_frames"][key][-1],chapter,line,"final-"+key+".png")
        else:
            timeline=media.compose(tmp,HERE,frames,scenes,spans)
        proof = media.verify_media(tmp,HERE,timeline)
        duration = float(proof["ffprobe"]["format"]["duration"])
        assert 45<=duration<=120 and len(proof["verified_scenes"])==len(scenes)==6
        if args.verify:
            assert all(proof[k]==previous[k] for k in ("file_sha256","captions_sha256","ffprobe"))
        else:
            proof.update(inputs=deps,ui=behavior,voice=voice,timeline=timeline)
            saved.write_text(json.dumps(proof,indent=2)+"\n",encoding="utf-8")
    print(f"PASS {duration:.2f} seconds, {proof['ffprobe']['format']['size']} bytes, six scenes, {voice}")


if __name__=="__main__":
    main()
