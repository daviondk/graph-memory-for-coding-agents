"""Capture actual interactions in the frozen R70 browser and reuse the audited local video pipeline."""
import importlib.util
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
HTML=HERE.parent/"demo/pinned-reachability.html"
PREVIOUS=HERE.parents[1]/"graph_memory_round68/walkthrough/record_demo.py"
spec=importlib.util.spec_from_file_location("r68_video_pipeline",PREVIOUS)
pipeline=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


def capture(work):
    frames,states={},{}
    errors,requests=[],[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        ctx=browser.new_context(viewport={"width":pipeline.media.WIDTH,"height":pipeline.media.HEIGHT},
                                offline=True,reduced_motion="reduce")
        page=ctx.new_page()
        page.add_init_script("("+pipeline.POINTER+")()")
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda req:requests.append(req.url))
        page.goto(HTML.as_uri())
        text=lambda k:page.locator(k).inner_text()
        check=lambda name:page.get_by_role("checkbox",name=name,exact=True)
        def ui():
            return dict(episode=page.locator("#episode").input_value(),file=page.locator("#file").input_value(),
                        depth=page.locator("#depth").input_value(),headline=text("#headline"),
                        explanation=text("#explain"),placed=text("#placed"),top=text("#top"),
                        active=page.locator("#events input:checked").evaluate_all("(a)=>a.map(e=>e.ariaLabel)"),
                        masks=text("#steps"))
        def save(key,part):
            name=f"{key}-{part}.png"
            page.screenshot(path=work/name,animations="disabled")
            return name
        def closeup():
            page.locator(".grid").evaluate("e=>scrollBy(0,e.getBoundingClientRect().top-30)")
        def pointer(element):
            box=element.bounding_box()
            assert box and 0<=box["y"]<pipeline.media.HEIGHT
            page.mouse.move(box["x"]+min(11,box["width"]/2),box["y"]+min(8,box["height"]/2),steps=6)
        def shot(key,control,action,overview=False):
            if overview:
                page.evaluate("scrollTo(0,0)")
            else:
                closeup()
            pointer(control)
            before=save(key,"before")
            action()
            if not overview:
                closeup()
            frames[key]=[before,save(key,"after")]
            states[key]=ui()
            row=states[key]
            assert row["episode"]=="68839dff12db8160/0" and row["depth"]=="3"
            assert check("Retain E52").is_disabled() and check("Retain E61").is_disabled()
            assert [v for v in row["active"] if v.startswith("Pin")]==["Pin E52","Pin E61"]
            return row
        choose=page.locator("#adverse")
        s=shot("pins",choose,choose.click,True)
        assert s["placed"]=="Replayed rank of F1: 3." and "A pinned search always retains this file." in s["explanation"]
        # Enter the best button from the distinct all-retained state, so the control action is visible.
        page.locator("#all").click()
        b=page.locator("#bestplay")
        s=shot("best",b,b.click)
        assert s["active"]==["Pin E52","Retain E52","Pin E61","Retain E61"] and s["placed"]=="Replayed rank of F1: 3."
        w=page.locator("#worstplay")
        s=shot("worst",w,w.click)
        assert s["placed"]=="Replayed rank of F1: 8." and s["active"][-2:]==["Retain E70","Retain E73"]
        control=check("Retain E70")
        s=shot("manual",control,control.uncheck)
        assert s["placed"]=="Replayed rank of F1: 3." and s["active"][-1]=="Retain E73" and "Retain E70" not in s["active"]
        page.locator("#file").select_option("12")
        s=shot("guaranteed",w,w.click)
        assert s["placed"]=="Replayed rank of F12: 2." and s["headline"]=="Guaranteed · F12 in the top 3"
        assert not errors and requests==[HTML.as_uri()]
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),states


if __name__=="__main__":
    pipeline.HERE=HERE
    pipeline.HTML=HTML
    pipeline.capture=capture
    pipeline.main()
