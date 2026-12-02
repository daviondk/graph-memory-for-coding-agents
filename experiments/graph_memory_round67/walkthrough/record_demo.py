"""Record actual controls from the pinned navigation replay ZIP and verify audio and frames."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
DEMO=HERE.parent/"demo"
BASE=EXP/"graph_memory_round55/demo_video"
sys.path.insert(0,str(DEMO));sys.path.insert(0,str(BASE))
import record as media
from package import ARCHIVE,serve_extracted
from capture import POINTER

PIN="a99c085d29875d154235a04328ed6aa3c61e91d26061897f52e5d737bde617ce"

def gethash(f):
    return sha256(f.read_bytes()).hexdigest()

def capture(work):
    assert gethash(ARCHIVE)==PIN
    expected=json.loads(gzip.decompress((DEMO/"expected.json.gz").read_bytes()))
    frames={};regions={};states={};requests=[];errors=[]
    with serve_extracted() as base,sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True)
        page=browser.new_page(viewport={"width":media.WIDTH,"height":media.HEIGHT},device_scale_factor=1,reduced_motion="reduce")
        page.add_init_script("("+POINTER+")()")
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda req:requests.append(req.url))
        page.goto(base)
        page.get_by_role("link",name="Replay agent navigation").click()
        navdata=json.loads(page.locator("#records").text_content())
        assert len(navdata["old"]["cases"])==179 and len(navdata["new"]["cases"])==175
        def snap(key,id,top,focus=None):
            node=page.locator(id)
            node.evaluate("(el,y)=>scrollBy(0,el.getBoundingClientRect().top-y)",top)
            pointer=page.locator(focus) if focus else node
            rect=pointer.bounding_box()
            assert rect and -10<rect["y"]<media.HEIGHT
            page.mouse.move(rect["x"]+min(11,rect["width"]/2),rect["y"]+min(8,rect["height"]/2),steps=8)
            name=f"{key}-{len(frames.setdefault(key,[]))}.png"
            page.screenshot(path=work/name,animations="disabled")
            frames[key].append(name)
        def panel(key,expected_hits):
            source=page.locator("#panel").input_value()
            m=page.locator("#S").input_value()+"_"+page.locator("#I").input_value()
            i=page.locator("#case").evaluate("el=>el.selectedIndex")
            current=navdata[source]["cases"][i]
            previous=expected[source][current["key"]][m]
            pool=expected[source]
            hits=sum(0<t[m]["rank"]<=3 for t in pool.values())
            assert hits==expected_hits and page.locator("#score").inner_text()==f"{hits} / {len(pool)} Hit@3 for this setting"
            five=page.locator("#rows td:nth-child(3)").all_text_contents()[:5]
            assert five==[navdata[source]["paths"][j] for j in previous["firstFive"]]
            s=dict(panel=source,n=len(pool),setting=m,hits=hits,issue=current["issue"],target_step=current["targetStep"],
                   target=navdata[source]["paths"][current["target"]],rank=previous["rank"])
            states[key]=s
            return s
        page.locator("#panel").select_option("old")
        page.locator("#I").select_option("off")
        panel("earlier",94);snap("earlier","h1",65,"#panel")
        page.locator("#I").select_option("real")
        panel("earlier_graph",99);snap("earlier_graph","#score",400,"#I")
        page.locator("#panel").select_option("new")
        a=panel("holdout",101);snap("holdout","#score",465,"#panel")
        assert a["issue"]=="django__django-10973" and a["rank"]==4 and not page.locator("#gold").is_visible()
        page.locator("#reveal").click()
        assert a["target"]=="django/db/backends/postgresql/client.py" and "rank #4" in page.locator("#gold").inner_text()
        panel("lost",101);snap("lost","#gold",540)
        page.locator("#I").select_option("off")
        z=panel("recover",105)
        assert z["target"]==a["target"] and z["rank"]==2 and "rank #2" in page.locator("#gold").inner_text()
        snap("recover","#gold",540)
        timeline=navdata["new"]["timeline"]
        assert timeline["versions"]==300 and timeline["forecasts"]==2481 and timeline["bytes"]==16384
        assert all(t in page.locator("#storage").inner_text() for t in ("2,481","300","16,384"))
        snap("storage","#storage",420);states["storage"]=timeline
        box=page.locator("#storage").bounding_box()
        regions["storage"]=dict(x=box["x"],y=box["y"],width=min(820,box["width"]),height=box["height"])
        page.locator("#cf summary").click()
        c=navdata["new"]["counterfactual"]
        assert c["complete"]==381 and c["joint"]==358 and c["mismatches"]==14
        assert page.locator("#record").input_value()=="joint" and page.locator("#mask").input_value()=="2"
        def witness(key,prediction):
            result=page.locator("#cf-result").inner_text()
            assert result=="Original top three: [1, 9, 14] · Reconstructed: "+prediction
            assert "astropy__astropy-14369" in page.locator("#cf-context").inner_text()
            states[key]=dict(result=result,summary=page.locator("#cf-totals").inner_text(),
                             record=page.locator("#record").input_value(),query="imports only")
            snap(key,"#cf-result",470,"#record")
            box=page.locator("#cf").bounding_box()
            regions[key]=dict(x=box["x"],y=box["y"],width=min(720,box["width"]),height=box["height"])
        witness("joint","[1, 2, 3]")
        page.locator("#record").select_option("complete")
        witness("restore","[1, 9, 14]")
        version=browser.version
        assert not errors and all(urlparse(req).netloc==urlparse(base).netloc for req in requests)
        browser.close()
    return dict(rendered_frames=frames,focus_bounds=regions),dict(states=states,browser=version,archive_sha256=PIN,external_requests=0,page_errors=errors)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    saved=HERE/"verification.json"
    old=json.loads(saved.read_bytes()) if args.verify else {}
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    inputs={p.name:sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest() for p in (HERE/"record_demo.py",HERE/"scenes.json",BASE/"record.py",BASE/"capture.py",BASE/"speak.ps1")}
    with TemporaryDirectory(prefix="capture-",dir=HERE) as name:
        work=Path(name)
        captured,ui=capture(work)
        voice,spans=media.voice(work,scenes)
        if args.verify:
            assert ui==old["ui"] and inputs==old["inputs"] and voice==old["voice"]
            timeline=old["timeline"]
            assert spans==[t["frames"] for t in timeline]
            for key,chapter,line in scenes:
                media.artwork(work,captured["rendered_frames"][key][-1],chapter,line,"final-"+key+".png",captured["focus_bounds"].get(key),1.45)
        else:
            encoder=media.run
            def command(*args):
                args=list(args)
                if "-crf" in args:args[args.index("-crf")+1]="12"
                return encoder(*args)
            media.run=command
            try:timeline=media.compose(work,HERE,captured,scenes,spans)
            finally:media.run=encoder
        proof=media.verify_media(work,HERE,timeline)
        size=int(proof["ffprobe"]["format"]["size"])
        seconds=float(proof["ffprobe"]["format"]["duration"])
        assert size<5_000_000 and 30<=seconds<150 and len(proof["verified_scenes"])==8
        if args.verify:
            assert all(proof[k]==old[k] for k in ("file_sha256","captions_sha256","ffprobe"))
        else:
            proof.update(ui=ui,inputs=inputs,voice=voice,timeline=timeline)
            saved.write_bytes((json.dumps(proof,indent=2,ensure_ascii=False)+"\n").encode())
    print(f"PASS {seconds:g} seconds, {size:,} bytes, eight verified audiovisual scenes")

if __name__=="__main__":
    main()
