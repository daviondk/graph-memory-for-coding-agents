"""Capture offline Chrome before and after each real action; validate the shipped media separately."""
import importlib.util
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
HTML=HERE.parent/"demo/grouped-replay.html"
SOURCE=HERE.parents[1]/"graph_memory_round68/walkthrough/record_demo.py"
spec=importlib.util.spec_from_file_location("r68_reviewed_media", SOURCE)
pipeline=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


def capture(tmp):
    states={}
    frames={}
    errors=[]
    requests=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        page=browser.new_context(viewport=dict(width=pipeline.media.WIDTH,height=pipeline.media.HEIGHT),
                                 offline=True,reduced_motion="reduce").new_page()
        page.add_init_script("("+pipeline.POINTER+")()")
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r:requests.append(r.url))
        page.goto(HTML.as_uri())
        def state():
            return dict(case=page.locator("#scene").input_value(),file=page.locator("#file").input_value(),
                        current=page.locator("#current").inner_text(),validity=page.locator("#validity").inner_text(),
                        labels=[page.locator("#stat"+str(i)).inner_text() for i in [0,1]],
                        scope=[page.locator("#scope"+str(i)).inner_text() for i in [0,1]],
                        pins=page.locator(".group-head input:checked").evaluate_all("(xs)=>xs.map(v=>v.getAttribute('aria-label'))"),
                        retained=page.locator(".source label:has(input:checked)").all_inner_texts(),
                        grouped=page.locator("#grpMode").get_attribute("aria-pressed")=="true")
        def align():
            page.locator(".panes").evaluate("e=>scrollBy(0,e.getBoundingClientRect().top-10)")
        def click(key,selector,overview=False):
            if overview:
                page.evaluate("scrollTo(0,0)")
            else:
                align()
            action=page.locator(selector)
            pos=action.bounding_box()
            assert pos and 0<=pos["y"]<pipeline.media.HEIGHT-10
            page.mouse.move(pos["x"]+10,pos["y"]+9,steps=6)
            first=key+"-before.png"
            page.screenshot(path=tmp/first,animations="disabled")
            pre=state()
            action.click()
            align()
            for node in ("#stat0","#stat1","#current","#validity"):
                b=page.locator(node).bounding_box()
                assert b["y"]>=0 and b["y"]+b["height"]<=pipeline.media.HEIGHT
            final=key+"-after.png"
            page.screenshot(path=tmp/final,animations="disabled")
            states[key]=dict(before=pre,after=state())
            # The imported validator uses the first supplied PNG as its steady-state reference.
            dwell=24 if key=="excluded" else 12
            frames[key]=[final] if "--verify" in sys.argv else [first]*dwell+[final]
            return states[key]["after"]
        s=click("best","#best1",True)
        assert s["case"]=="0" and s["file"]=="4" and s["current"].endswith("F4 ranks 1.")
        assert s["pins"]==["Require group 2"] and [v.strip() for v in s["retained"]]==["E104"]
        s=click("independent","#worst0")
        assert not s["grouped"] and s["current"].endswith("F4 ranks 8.") and "splits a group" in s["validity"]
        assert [v.strip() for v in s["retained"]]==["E98","E104"]
        s=click("grouped","#worst1")
        assert s["grouped"] and s["current"].endswith("F4 ranks 2.") and s["labels"][1]=="Guaranteed in top 3"
        assert [v.strip() for v in s["retained"]]==["E95","E98","E104"]
        page.locator("#scene").select_option("1")
        page.locator("#best0").click()
        s=click("excluded","#best1")
        pre=states["excluded"]["before"]
        assert pre["current"].endswith("F2 ranks 3.") and "splits a group" in pre["validity"]
        assert s["case"]=="1" and s["current"].endswith("F2 ranks 4.") and s["labels"][1]=="Unreachable in top 3"
        assert s["pins"]==["Require group 2"] and [v.strip() for v in s["retained"]]==["E60","E65","E70"]
        assert not errors and requests==[HTML.as_uri()]
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),states


if __name__=="__main__":
    pipeline.HERE,pipeline.HTML,pipeline.capture=HERE,HTML,capture
    pipeline.main()
