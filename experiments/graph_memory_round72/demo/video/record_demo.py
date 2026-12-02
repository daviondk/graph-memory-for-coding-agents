"""Capture actual interactions in the frozen local page and verify encoded pictures and audio."""
import importlib.util
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
HTML=HERE.parent/"exact-position.html"
SOURCE=HERE.parents[2]/"graph_memory_round68/walkthrough/record_demo.py"
spec=importlib.util.spec_from_file_location("r68_reviewed_media",SOURCE)
pipeline=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


def capture(tmp):
    states={}
    frames={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        page=browser.new_context(viewport=dict(width=pipeline.media.WIDTH,height=pipeline.media.HEIGHT),
                                 offline=True,reduced_motion="reduce").new_page()
        page.add_init_script("("+pipeline.POINTER+")()")
        errors=[]
        urls=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r:urls.append(r.url))
        page.goto(HTML.as_uri())
        def state():
            return dict(case=page.locator("#scene").input_value(),file=page.locator("#file").input_value(),
                start=page.locator("#start").input_value(),current=page.locator("#position").inner_text(),
                note=page.locator("#note").inner_text(),scope=page.locator("#scope").inner_text(),
                full=page.locator("#raw").inner_text(),compact=page.locator("#hot").inner_text(),simple=page.locator("#naive").inner_text(),
                checked=page.locator("#events input:checked").evaluate_all("(xs)=>xs.map(v=>v.getAttribute('aria-label'))"))
        def act(key,selector,value=None):
            page.evaluate("scrollTo(0,0)")
            loc=page.locator(selector)
            pos=loc.bounding_box()
            assert pos and 0<=pos["y"]<pipeline.media.HEIGHT-10
            page.mouse.move(pos["x"]+12,pos["y"]+10,steps=6)
            first=key+"-before.png"
            page.screenshot(path=tmp/first,animations="disabled")
            pre=state()
            if value is None:
                loc.click()
            else:
                loc.select_option(str(value))
            final=key+"-after.png"
            page.screenshot(path=tmp/final,animations="disabled")
            post=state()
            assert pre["full"]==pre["compact"] and post["full"]==post["compact"]
            for id in ["slots","raw","hot","naive","position","note"]:
                box=page.locator("#"+id).bounding_box()
                assert box and 0<=box["y"]<pipeline.media.HEIGHT-box["height"]
            frames[key]=[final] if "--verify" in sys.argv else [first]*16+[final]
            states[key]=dict(before=pre,after=post)
            return post
        r=act("rank",'[aria-label="Position 1, attainable"]')
        assert r["current"]=="F1 currently ranks 1." and "Keep search 1" in r["checked"]
        page.locator('[aria-label="Position 3, attainable"]').click()
        r=act("hole",'[aria-label="Position 2, unavailable"]')
        assert r["current"]=="F1 currently ranks 3." and "all 2 legal states" in r["note"]
        r=act("recovered","#scene",1)
        assert r["current"]=="F7 currently ranks 2." and "F7" not in r["simple"] and r["full"]=="F2 → F7 → F9"
        page.locator("#scene").select_option("2")
        r=act("expired","#start",1)
        assert states["expired"]["before"]["current"]=="F2 currently ranks 1." and r["current"]=="F2 currently ranks 6."
        assert r["full"]=="F7 → F8 → F4"
        assert not errors and urls==[HTML.as_uri()]
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),states


if __name__=="__main__":
    pipeline.HERE,pipeline.HTML,pipeline.capture=HERE,HTML,capture
    pipeline.main()
