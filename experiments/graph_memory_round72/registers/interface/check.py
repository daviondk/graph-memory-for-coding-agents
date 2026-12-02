"""Verify every visible queue, ranking and boundary against independently reconstructed/frozen inputs."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from PIL import Image,ImageChops

HERE=Path(__file__).resolve().parent
HTML=HERE/"register-memory.html"


def unique(items):
    return list(dict.fromkeys(items))


def reconstruct(history):
    backwards=list(reversed(history))
    touched=unique(e["action"][1] for e in backwards if e["action"])[:3]
    reads=unique(e["action"][1] for e in backwards if e["action"] and e["action"][0]=="read")[:3]
    searches=[e["search"] for e in backwards if e["search"]]
    past=unique(p for paths in searches for p in paths)[:3]
    return {"T":touched,"R":reads,"S":past},min(3,len(searches[0])) if searches else 0


def main():
    verify="--verify" in sys.argv
    scenes=json.loads((HERE/"cases.json").read_bytes())
    frozen=json.loads((HERE/"expected.json").read_bytes())
    proof={}
    with TemporaryDirectory(dir=HERE) as tmp,sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        for tag,width,height in (("desktop",1280,840),("mobile",390,844)):
            ctx=browser.new_context(viewport=dict(width=width,height=height),offline=True,reduced_motion="reduce")
            page=ctx.new_page()
            urls=[]
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.on("request",lambda r:urls.append(r.url))
            page.goto(HTML.as_uri())
            checked=Counter()
            def values(selector):
                return [int(s[1:]) for s in page.locator(selector+" .chip").all_text_contents()]
            for i,(s,truth) in enumerate(zip(scenes,frozen,strict=True)):
                page.locator("#case").select_option(str(i))
                assert page.locator("#end").is_disabled() and not page.locator("#actual").inner_text()
                page.locator("#restart").click()
                for j,(e,exp) in enumerate(zip(s["events"],truth["states"],strict=True)):
                    assert e["node"]==exp["node"]
                    expected,n=reconstruct(s["events"][:j])
                    assert page.locator("#counter").inner_text().startswith(str(j)+" / ")
                    for key,v in expected.items():
                        assert values("#"+key)==v
                        checked["queue_values"]+=1
                    assert int(page.locator("#count").inner_text())==n
                    assert exp["sizes"]["3"]==[len(expected[k]) for k in ("T","R","S")]+[n]
                    assert page.locator("#events li").count()==j
                    for typ in ("read","edit"):
                        page.locator("#"+typ).click()
                        actual=page.locator("#actual")
                        assert actual.is_hidden() and not actual.text_content() and page.locator("#reveal").get_attribute("aria-expanded")=="false"
                        for mode,rs in exp["rankings"][typ].items():
                            assert values("#"+mode)==rs
                            checked["frozen_rankings"]+=1
                        page.locator("#reveal").click()
                        seen=actual.inner_text()
                        assert actual.is_visible()
                        if e["search"]:
                            assert "Recorded search: "+", ".join("F"+str(p) for p in e["search"])+"." in seen
                        if e["action"]:
                            kind,p=e["action"]
                            assert "Recorded "+kind+": F"+str(p)+"." in seen
                            rs=exp["rankings"][kind]["k3"]
                            loc="position "+str(rs.index(p)+1)+"." if p in rs else "outside the top three."
                            assert loc in seen
                            assert ("are set to" in seen)==(typ!=kind)
                        checked["hidden_revealed_pairs"]+=1
                    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    if j+1<len(s["events"]):
                        page.locator("#next").click()
                        assert not page.locator("#actual").text_content()
                    checked["prefixes"]+=1
                page.locator("#prev").click()
                assert not page.locator("#actual").text_content()
                page.locator("#end").click()
                assert page.locator("#next").is_disabled()
            page.locator("#case").select_option("1" if tag=="desktop" else "0")
            if tag=="desktop":
                page.locator("#reveal").click()
            screenshot=HERE/("preview-"+tag+".png")
            new=Path(tmp)/screenshot.name if verify else screenshot
            page.screenshot(path=new,full_page=True,animations="disabled")
            if verify:
                oldimg=Image.open(screenshot).convert("RGB")
                newimg=Image.open(new).convert("RGB")
                assert newimg.size==oldimg.size
                hist=ImageChops.difference(oldimg,newimg).convert("L").histogram()
                assert sum(hist[16:])<oldimg.width*oldimg.height*.012
            assert not errors and urls==[HTML.as_uri()]
            proof[tag]=dict(checked,viewport=[width,height],full_document=list(Image.open(new).size),external_requests=0,
                            horizontal_overflow=False,png_sha256=hashlib.sha256(screenshot.read_bytes()).hexdigest())
            ctx.close()
        browser.close()
    proof["html_sha256"]=hashlib.sha256(HTML.read_bytes()).hexdigest()
    proof["frozen_forecasts_sha256"]=hashlib.sha256((HERE.parent/"forecasts.json.gz").read_bytes()).hexdigest()
    path=HERE/"verification.json"
    if verify:
        assert json.loads(path.read_bytes())==proof
    else:
        path.write_text(json.dumps(proof,indent=2)+"\n",encoding="utf-8")
    print(proof)


if __name__=="__main__":
    main()
