"""Reproduce the R69 offline reachability walkthrough and verify the actual H.264/AAC recording."""
import importlib.util
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
HTML=HERE.parent/"demo/file-reachability.html"
PREVIOUS=HERE.parents[1]/"graph_memory_round68/walkthrough/record_demo.py"
spec=importlib.util.spec_from_file_location("prior_walkthrough",PREVIOUS)
pipeline=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)

def capture(work):
    frames,states={},{}
    errors,requests=[],[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        page=browser.new_context(viewport={"width":pipeline.media.WIDTH,"height":pipeline.media.HEIGHT},
                                 offline=True,reduced_motion="reduce").new_page()
        page.add_init_script("("+pipeline.POINTER+")()")
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda req: requests.append(req.url));page.goto(HTML.as_uri())
        def snapshot(key,selector,y):
            focus=page.locator(selector).first
            focus.evaluate("(e,y)=>scrollBy(0,e.getBoundingClientRect().top-y)",y)
            box=focus.bounding_box()
            assert box and 0<=box["y"]<pipeline.media.HEIGHT
            page.mouse.move(box["x"]+9,box["y"]+9,steps=6)
            path=key+".png"
            page.screenshot(path=work/path,animations="disabled");frames[key]=[path]
            def text(css):
                return page.locator(css).inner_text()
            states[key]=dict(panel=page.locator("#dataset").input_value(),episode=page.locator("#episode").input_value(),
                  file=page.locator("#file").input_value(),end=page.locator("#end").input_value(),headline=text("#headline"),
                  retained=page.locator("#events input:checked").evaluate_all("(xs)=>xs.map(e=>e.getAttribute('aria-label'))"),
                  placed=text("#placed"),top=text("#top"),proof=text("#steps"),context=text("#context"))
            return states[key]
        page.locator("#collective").click()
        page.locator("#all").click()
        first=snapshot("initial","h1",14)
        assert first["retained"]==["Retain E45","Retain E48","Retain E51"] and first["placed"]=="Current rank of F12: 1."
        page.get_by_role("checkbox",name="Retain E48").uncheck()
        single=snapshot("single","#events",260)
        assert single["retained"]==["Retain E45","Retain E51"] and single["placed"]=="Current rank of F12: 3."
        page.get_by_role("checkbox",name="Retain E51").uncheck()
        joint=snapshot("both","#placed",485)
        assert joint["retained"]==["Retain E45"] and joint["placed"]=="Current rank of F12: absent."
        page.get_by_role("button",name="Use E51").click()
        cert=snapshot("witness","#steps",285)
        assert cert["retained"]==["Retain E48","Retain E51"] and cert["placed"]=="Current rank of F12: 1." and "9/40" in cert["top"]
        page.locator("#changing").click()
        page.get_by_role("button",name="Use E109").click()
        blockers=snapshot("blockers","#steps",290)
        assert blockers["placed"]=="Current rank of F12: 2." and "F13" in blockers["top"]
        assert [row.locator("td").nth(2).inner_text() for row in page.locator("#steps tr").all()]==["F11","F13"]
        page.locator("#dataset").select_option("mimo69")
        held=snapshot("heldout","#context",220)
        assert "18 of 269 episodes" in held["context"]
        assert not errors and requests==[HTML.as_uri()]
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),states

if __name__=="__main__":
    pipeline.HERE=HERE
    pipeline.HTML=HTML
    pipeline.capture=capture
    pipeline.main()
