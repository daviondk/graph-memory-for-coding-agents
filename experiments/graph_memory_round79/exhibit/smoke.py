"""Check the real localhost entry point against scalar world enumeration and SQL ranks."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from serve import HERE,study
from operators import sort_or_cohort


def fetch(url):
    with urlopen(url,timeout=12) as res:return res.read()


def top_ids(case,world):
    ev,fixed,groups,_=case
    active=fixed
    for j,g in enumerate(groups):
        if world>>j&1:active|=g
    scores={}
    for i,(den,row) in enumerate(ev):
        if not active>>i&1:continue
        for pos,p in enumerate(row):
            prev=scores.get(p,(0,0,0))
            scores[p]=(prev[0]+Fraction(1,den),i,-pos)
    return list(sorted(scores,key=scores.get,reverse=True))[:2]


def browser(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        edge=pw.chromium.launch(channel="msedge",headless=True)
        for width,height in ((1140,840),(390,844)):
            page=edge.new_page(viewport=dict(width=width,height=height))
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("document.querySelector('#files').children.length===1")
            assert "Identical maps" in page.locator("#proof").inner_text()
            page.select_option("#batch","all")
            page.wait_for_function("document.querySelector('#files').children.length>1")
            before=page.locator("#raw").get_attribute("href")
            assert page.locator("#target").is_disabled()
            page.locator("#groups input").first.uncheck()
            page.wait_for_function("(old)=>document.querySelector('#raw').getAttribute('href')!==old",arg=before)
            page.locator("#run").click()
            page.wait_for_function("!document.querySelector('#run').disabled")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth") and not errors,errors
            page.close()
        edge.close()


def check(url):
    assert b"Physical query plans" in fetch(url)
    catalog=json.loads(fetch(url+"/api/catalog"))
    jobs,selection=study.load()
    assert {v["id"] for v in catalog["windows"]}==set(selection)
    selected=[catalog["default"]]+[next(v["id"] for v in catalog["windows"] if v["family"]==f) for f in ("moatless","codestory")]
    n=0
    for uid in selected:
        case=jobs[uid][0]
        ev,fixed,groups,target=case
        scalar=sort_or_cohort(ev,fixed,groups,False)
        full=(1<<len(groups))-1
        for world in sorted({0,full//2,full}):
            for batch in ("single","all"):
                paths=[target] if batch=="single" else sorted(scalar)
                query=urlencode(dict(id=uid,target=str(target),world=world,batch=batch))
                state=json.loads(fetch(url+"/api/compare?"+query))
                want=[[str(p),format(scalar[p],"x")] for p in paths]
                digest=sha256(json.dumps(want,separators=(",",":")).encode()).hexdigest()
                assert {p["digest"] for p in state["plans"].values()}=={digest}
                assert set(state["plans"])=={"All","One","Relative"}
                assert all(len(p["ns"])==6 and min(p["ns"])>0 for p in state["plans"].values())
                assert [v["id"] for v in state["sql"]["top"]]==list(map(str,top_ids(case,world)))
                assert state["files"]==[dict(id=str(p),worlds=scalar[p].bit_count(),second=bool(scalar[p]&(1<<world))) for p in paths]
                n+=1
    try:fetch(url+"/api/compare?id=missing")
    except HTTPError as e:assert e.code==400
    else:raise AssertionError("Invalid archive ID accepted")
    return n


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="verify without modifying archived results")
    cli.add_argument("--browser",action="store_true",help="also exercise Edge desktop and mobile layouts")
    args=cli.parse_args()
    with subprocess.Popen([sys.executable,"-B",str(HERE/"serve.py"),"--port","0"],stdout=subprocess.PIPE,text=True) as proc:
        try:
            url=proc.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:"),url
            checked=check(url)
            if args.browser:browser(url)
            print("Verified",checked,"live HTTP comparisons, scalar maps and SQL ranking; browser:",args.browser)
        finally:proc.terminate()
