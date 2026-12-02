"""Independent ranking/certificate oracle and live HTTP browser checks."""
from collections import Counter
from contextlib import closing
from itertools import combinations
from math import lcm
import os
from pathlib import Path
import tempfile
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen
import json
import sys
from http.server import ThreadingHTTPServer

from playwright.sync_api import sync_playwright
from explain_app import EXAMPLES,HERE,archive,get_window,handler,open_read


def oracle(dbpath,key):
    run,session,stop,mode,raw=EXAMPLES[key]
    with closing(open_read(dbpath)) as db:
        sid=db.execute("select id from session where run=? and token=?",(run,session)).fetchone()[0]
        w=get_window(db,sid,stop,mode)
    required,*optional=w["masks"]
    unit=lcm(*(e["width"] for e in w["events"]))
    rows=[(unit//e["width"],e["files"]) for e in w["events"]]
    won=set()
    ranks={}
    for world in range(1<<len(optional)):
        active=required | sum(m for j,m in enumerate(optional) if world>>j&1)
        scores,latest=Counter(),{}
        for j,(weight,paths) in enumerate(rows):
            if active>>j&1:
                for i,p in enumerate(paths):
                    scores[p]+=weight
                    latest[p]=(j,-i)
        if raw in scores:
            ranks[world]=1+sum((scores[q],latest[q])>(scores[raw],latest[raw]) for q in scores)
            if ranks[world]==2:
                won.add(world)
    return won,ranks


def check_certificate(data,worlds,ranks):
    current=data["world"]
    assert data["witnesses"]==len(worlds) and data["rank"]==ranks.get(current)
    if not worlds:
        assert data["nearest"] is None and data["pins"]==0 and data["arbitrary"] is None
        return
    assert data["arbitrary"] in worlds
    if current in worlds:
        assert data["nearest"]==current and data["pins"] is None
        return
    assert min(worlds,key=lambda w:((w^current).bit_count(),w))==data["nearest"]
    for pins in (data["pins"],data["greedy"]):
        assert all((current^v)&pins for v in worlds)
    k=data["pins"].bit_count()
    for c in combinations(range(len(data["groups"])),k-1):
        m=sum(1<<i for i in c)
        assert any(not((current^v)&m) for v in worlds)


def get(root,path):
    with urlopen(root+path,timeout=20) as res:
        return json.load(res)


def checks(path,root,folder,render):
    render_dir = folder if "--verify" in sys.argv else HERE
    oracles={key:oracle(path,key) for key in EXAMPLES}
    large=get(root,"/explain/api")
    first=get(root,"/explain/api?case=grouped")
    assert (large["witnesses"],large["pins"].bit_count(),large["greedy"].bit_count())==(7104,4,14)
    assert large["arbitrary"]!=large["nearest"] and large["rank"]==3
    assert (first["witnesses"],first["nearest"],first["rank"])==(1,1,4)
    for k,data in (("independent",large),("grouped",first)):
        initial=data["world"]
        selected=[initial,0,data["nearest"],initial^1] if k=="independent" else list(range(4))
        for mask in selected:
            out=get(root,f"/explain/api?case={k}&world={mask}")
            check_certificate(out,*oracles[k])
    for q in ("case=bad","case=independent&world=32768","case=grouped&file=999","case=grouped&world=0&world=1"):
        try:
            get(root,"/explain/api?"+q)
        except HTTPError as e:
            assert e.code==400
        else:
            raise AssertionError(q)
    missing=next(raw for raw,_ in first["files"] if get(root,"/explain/api?case=grouped&file="+raw)["witnesses"]==0)
    errors=[]; foreign=set()
    exe=next((str(p) for p in (Path(os.environ.get("PROGRAMFILES(X86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe",
                               Path(os.environ.get("PROGRAMFILES","C:/Program Files"))/"Google/Chrome/Application/chrome.exe") if p.exists()),None)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=exe,env={**os.environ,"TEMP":str(folder),"TMP":str(folder)},
            args=["--disable-background-networking","--disk-cache-size=1048576","--disable-gpu-shader-disk-cache"])
        try:
            for width,height,name in ((1280,920,"desktop"),(390,844,"mobile")):
                page=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.on("request",lambda req:foreign.add(req.url) if not req.url.startswith(root+"/") else None)
                page.goto(root+"/explain",wait_until="networkidle")
                def settled(world,case):
                    page.wait_for_function("args=>document.body.dataset.world===String(args[0]) && document.body.dataset.case===args[1] && document.body.getAttribute('aria-busy')==='false'",
                                           arg=[world,case])
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                settled(large["world"],"independent")
                assert page.locator("#rank").inner_text()=="#3"
                assert page.locator("#lock-count").inner_text()=="Hold 4 groups" and "14 groups" in page.locator("#greedy").inner_text()
                assert page.locator("#world-count").inner_text()=="7,104 / 32,768"
                assert page.locator("#lock-list .pill").count()==4
                assert page.locator("#change-list").inner_text()=="E11 OFF" and page.get_by_label("E11",exact=True).is_checked()
                assert page.locator("#pinned").inner_text()=="E16 always ON"
                assert "10 groups" in page.locator("#arbitrary").inner_text()
                if render and name=="desktop":
                    page.screenshot(path=str(render_dir/"explain-desktop.png"))
                page.locator("#replay").click();settled(large["nearest"],"independent")
                assert page.locator("#rank").inner_text()=="#2" and page.locator("#replay").is_disabled()
                assert page.locator("#lock-count").inner_text()=="No blocking certificate"
                page.locator("#reset").click();settled(large["world"],"independent")
                page.locator("#example").select_option("grouped");settled(3,"grouped")
                assert page.locator("#groups input").count()==2
                assert page.get_by_label("E1 + E2",exact=True).is_checked() and page.locator("#pinned").inner_text()=="E4 always ON"
                page.get_by_label("E3",exact=True).click();settled(1,"grouped")
                assert page.locator("#rank").inner_text()=="#2"
                page.get_by_label("E1 + E2",exact=True).click();settled(0,"grouped")
                assert page.locator("#lock-list").inner_text()=="E1 + E2 OFF"
                assert page.locator("#change-list").inner_text()=="E1 + E2 ON"
                shared=page.url
                page.goto(shared,wait_until="networkidle");settled(0,"grouped")
                assert page.locator("#lock-list").inner_text()=="E1 + E2 OFF"
                if render and name=="mobile":
                    page.screenshot(path=str(render_dir/"explain-mobile.png"),full_page=True)
                page.locator("#file").select_option(missing)
                page.wait_for_function("document.body.dataset.status==='unreachable' && document.body.getAttribute('aria-busy')==='false'")
                assert page.locator("#replay").is_disabled() and page.locator("#lock-count").inner_text()=="No locks needed"
                page.locator("#sqlite").click()
                page.wait_for_function("document.querySelector('#now')?.textContent==='4'")
                assert not page.locator("#error").inner_text()
                page.close()
        finally:
            browser.close()
    assert not errors and not foreign
    return dict(oracle_worlds=sum(2**len(x["groups"]) for x in (large,first)),
                full_window_witnesses=len(oracles["independent"][0]),grouped_witnesses=len(oracles["grouped"][0]),
                examples=len(EXAMPLES),checked_assignments=8,viewports=[1280,390],foreign_requests=0,
                javascript_errors=0,invalid_api_checks=4,archive_navigated=True,grouped_off_lock_checked=True,shareable_state_replayed=True,
                default_nearest_edits=(large["world"]^large["nearest"]).bit_count(),
                default_reference_edits=(large["world"]^large["arbitrary"]).bit_count(),
                default_minimum_locks=large["pins"].bit_count(),default_greedy_locks=large["greedy"].bit_count())


if __name__=="__main__":
    with archive(None) as p, tempfile.TemporaryDirectory(dir=HERE,prefix=".ui-") as scratch:
        class Quiet(handler(p)):
            def log_message(self, *_): pass
        with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http:
            thread=Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                result=checks(p,f"http://127.0.0.1:{http.server_port}",Path(scratch),"--render" in sys.argv)
            finally:
                http.shutdown();thread.join()
    record=HERE/"interface-verification.json"
    if "--verify" in sys.argv:
        assert json.loads(record.read_text(encoding="utf-8"))==result
    else:
        record.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(result)

