"""Exercise the unpacked SQLite demo in a desktop and a mobile browser (optional Playwright)."""
from contextlib import contextmanager
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
START="405caf34d52dc85b3655ad2f"
TARGET="packages/playwright-core/src/tools/dashboard/dashboardApp.ts"


@contextmanager
def serve(folder):
    proc=subprocess.Popen([sys.executable,"-I","-B","serve.py","--port","0"],cwd=folder,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    try:
        url=proc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        yield url
    finally:
        proc.terminate();proc.wait(timeout=10);proc.stdout.close()


def ranked(page):
    return [int(s)-1 for s in page.locator("#rank tr td:nth-child(3)").all_text_contents()]


def mutate(page,action):
    with page.expect_response(lambda r: "/state?" in r.url) as reply:
        action()
    data=reply.value.json()
    page.wait_for_function("""(x)=> document.body.dataset.loaded===x.id &&
      JSON.stringify([...document.querySelectorAll('#rank tr')].map(tr=>Number(tr.cells[2].textContent)-1))===JSON.stringify(x.order) &&
      document.getElementById('goldHead').hidden===!x.evaluation &&
      [...document.querySelectorAll('#events input')].every(e=>e.checked===!x.revoked.includes(e.value))""",arg=data)
    assert page.locator("#rank tr td:nth-child(2)").all_text_contents()==[data["paths"][i] for i in data["order"]]
    return data


def fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def check(page,url):
    page.goto(url)
    page.wait_for_function("(q)=>document.body.dataset.loaded===q",arg=START)
    assert page.locator("#query option").count()==345 and page.locator("#rank tr").count()==20
    assert page.locator("#rank tr:nth-child(1) td:nth-child(2)").inner_text()==TARGET
    assert page.locator("#goldHead").is_hidden() and not page.locator("#summary").inner_text()
    assert page.locator("#rank tr.gold").count()==0
    count_rows=0
    for m in ("native","history","guard","path","path_history"):
        data=mutate(page,lambda:page.select_option("#mode",m))
        assert "evaluation" not in data
        assert set(data["order"])==set(range(20))
        if m=="guard": assert set(data["order"][:10])==set(data["history"][:10])
        if m=="native": assert data["order"].index(data["paths"].index(TARGET))==15
        if m=="path_history": assert data["order"].index(data["paths"].index(TARGET))==0
        count_rows+=1
    page.locator("#events summary").first.click()
    assert page.locator("#events ul").first.is_visible()
    fits(page)
    data=mutate(page,lambda:page.get_by_role("checkbox",name="Use d8c56b0253").uncheck())
    assert data["order"].index(data["paths"].index(TARGET))==8
    data=mutate(page,lambda:page.locator("#gold").check())
    ev=data["evaluation"]
    assert page.locator("#rank .gold").count()==len(ev["gold"])
    assert page.locator("#summary").inner_text()==f"Relevant files retrieved: {ev['hits5']}/{ev['n']} at five, {ev['hits10']}/{ev['n']} at ten."
    data=mutate(page,lambda:page.get_by_role("checkbox",name="Use d8c56b0253").check())
    assert data["order"].index(data["paths"].index(TARGET))==0
    noanchor=page.locator("#query option").evaluate_all("(xs)=>xs.find(e=>e.text.includes('trace2code')).value")
    data=mutate(page,lambda:page.select_option("#query",noanchor))
    assert data["anchors"]==[] and "evaluation" not in data and not data["revoked"]
    assert page.locator("#goldHead").is_hidden() and not page.locator("#gold").is_checked()
    assert page.locator("#events input").count()==0
    for m in ("native","history","guard","path","path_history"):
        data=mutate(page,lambda:page.select_option("#mode",m))
        assert ranked(page)==list(range(20)) and not data["events"]
        count_rows+=1
    fits(page)
    page.get_by_role("link",name="SQLite updates").click()
    page.wait_for_function("() => document.querySelectorAll('#rankings tr').length === 8")
    initial=page.locator("#rankings").inner_text()
    assert "53 B" in page.locator("#costs tr").first.inner_text() and "24 B" in page.locator("#costs tr").first.inner_text()
    for k in (1,8,7,0):
        page.locator("#advance").fill(str(k))
        page.wait_for_function("(k)=>document.querySelectorAll('#history summary.modeled').length===k",arg=k)
        assert page.locator("#history .event").count()==8
        if k==8:
            assert set(page.locator("#rankings tr td:nth-child(3)").all_text_contents())=={"0"}
            assert page.locator("#payload").text_content()=="(empty)"
        fits(page)
    assert page.locator("#rankings").inner_text()==initial
    page.select_option("#method","half")
    assert "Exact scores" in page.locator("#scoreDetail").inner_text()
    page.select_option("#case","hpack")
    page.wait_for_function("() => document.getElementById('commit').textContent.startsWith('python-hyper/hpack')")
    assert "31 B" in page.locator("#costs tr").first.inner_text() and "32 B" in page.locator("#costs tr").first.inner_text()
    back=page.locator('nav a[href="/"]')
    assert back.inner_text().strip()=="Back to file retrieval"
    back.click()
    page.wait_for_function("(q)=>document.body.dataset.loaded===q",arg=START)
    assert page.locator("#rank tr:nth-child(1) td:nth-child(2)").inner_text()==TARGET
    fits(page)
    return dict(cases=345,case_mode_pairs=count_rows,focal_native_full_retracted=[16,1,9],
                anchor_free_modes=5,gold_reveal_reset=True,ages=[0,1,8,7,0],back_navigation=True)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--channel",choices=("msedge","chrome","chromium"),default="msedge")
    cli.add_argument("--record",action="store_true")
    args=cli.parse_args()
    bundle=HERE/"graph-memory-demo.zip"
    proof={"zip_sha256":sha256(bundle.read_bytes()).hexdigest(),"channel":args.channel,"viewports":{}}
    with TemporaryDirectory(dir=HERE) as tmp, zipfile.ZipFile(bundle) as archive, sync_playwright() as pw:
        assert archive.testzip() is None
        archive.extractall(tmp)
        browser=pw.chromium.launch(channel=args.channel,headless=True)
        proof["browser_version"]=browser.version
        with serve(tmp) as url:
            for width,height in ((1280,920),(390,844)):
                page=browser.new_page(viewport={"width":width,"height":height})
                errs,urls=[],[]
                page.on("pageerror",lambda e:errs.append(str(e)))
                page.on("request",lambda r:urls.append(r.url))
                result=check(page,url)
                assert not errs and all(u.startswith(url) for u in urls),(errs,urls)
                result.update(errors=0,external_requests=0,horizontal_overflow=0)
                proof["viewports"][f"{width}x{height}"]=result
                page.close()
        browser.close()
    if args.record:
        (HERE/"ui-check.json").write_bytes((json.dumps(proof,indent=2)+"\n").encode())
    print(json.dumps(proof))


if __name__=="__main__":
    main()
