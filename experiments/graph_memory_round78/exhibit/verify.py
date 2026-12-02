"""Independently enumerate each price-capped answer in SQLite and exercise the live UI."""
from contextlib import closing, contextmanager
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError
from urllib.request import urlopen
from serve import CAPS, EXAMPLE, HERE, handler, old, prepare


def submasks(mask):
    sub = mask
    while sub:
        yield sub
        sub = (sub-1) & mask
    yield 0


@contextmanager
def temporary_site():
    with old.archive(None) as dbpath:
        class Quiet(handler(dbpath)):
            def log_message(self,*args):
                pass
        with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as server:
            th = threading.Thread(target=server.serve_forever,daemon=True)
            th.start()
            try:
                yield dbpath,"http://127.0.0.1:"+str(server.server_port)
            finally:
                server.shutdown()
                th.join()


def sql_checks(path):
    api = prepare(path)
    ex = EXAMPLE
    target = ex["target"]
    run, mode, token, stop = ex["window"]
    with closing(old.open_read(path)) as db:
        sid = db.execute("SELECT id FROM session WHERE run=? AND token=?", (run,token)).fetchone()[0]
        window = old.get_window(db,sid,stop,mode)
        assert window["masks"] == [ex["fixed"],*ex["groups"]]
        worlds = {}
        for mask in range(1<<len(ex["groups"])):
            removed = sum(g for j,g in enumerate(ex["groups"]) if mask>>j&1)
            ordering = old.ranking(db,window,window["full"]^removed)
            if len(ordering)>1 and int(ordering[1]["file"])==target:
                price = sum(v for i,v in enumerate(ex["weights"]) if mask>>i&1)
                worlds[mask] = (price,mask.bit_count(),mask)
    checked = 0
    for budget in CAPS:
        baseprice = min(worlds.values())[0]
        cap = None if budget=="unlimited" else baseprice+int(budget=="minimum_plus_one")
        allowed = {k:v for k,v in worlds.items() if cap is None or v[0]<=cap}
        truth = {p:min((v for k,v in allowed.items() if not k&p),default=None) for p in ex["masks"]}
        for p in ex["masks"]:
            data = api(sid,stop,mode,target,budget,p)
            releases = {p^s for s in submasks(p) if truth[s] is not None}
            nearest = sorted(k for k in releases if k.bit_count()==min(x.bit_count() for x in releases))
            minimal = {c for c in submasks(p) if truth[c] is None
                       and all(truth[t] is not None for t in submasks(c) if t!=c)}
            assert data["release"]==nearest[0] and set(data["conflicts"])==minimal
            assert data["alternatives"] == (nearest if nearest[0] else [])
            restored = p^nearest[0]
            m = data["witness"]["removed"]
            assert (data["witness"]["price"],m.bit_count(),m)==truth[restored]
            assert data["witness"]["remaining"]==restored and int(data["witness"]["ranking"][1]["file"])==target
            checked += 1
    sample = api(sid,stop,mode,target,"unlimited",ex["core"])
    assert sample["alias"]==5 and sample["original_rank"]==5 and sample["alternatives"]==[1,8,16]
    return dict(sql_worlds=1<<len(ex["groups"]),rank_two_worlds=len(worlds),budgeted_selections=checked,
                alternatives=sample["alternatives"],minimal_conflicts=sample["conflicts"])


def stream_checks(path,url):
    run, mode, token, last = EXAMPLE["window"]
    uid=EXAMPLE["target"]
    # Visit a later prefix first, then revisit the past and continue.
    observed={}
    with closing(old.open_read(path)) as db:
        sid=db.execute("SELECT id FROM session WHERE run=? AND token=?",(run,token)).fetchone()[0]
        for k in (3,1,3,*range(1,last+1),2):
            with urlopen(url+f"/api/stream?stop={k}") as response:
                row=json.load(response)
            if k in observed:
                assert row==observed[k]
            observed[k]=row
            window=old.get_window(db,sid,k,mode)
            window["masks"]=[1<<(k-1)]+[1<<i for i in range(k-1)]
            initial=old.ranking(db,window,window["full"])
            assert row["initial_rank"]==next((r["rank"] for r in initial if int(r["file"])==uid),None)
            assert row["cumulative_mentions"]==sum(len(e["files"]) for e in window["events"])
            assert row["distinct_files"]==len(set(f for e in window["events"] for f in e["files"]))
            assert row["previous_history_mentions"]==row["cumulative_mentions"]-len(row["received"])
            assert row["received"]==[window["names"][f] for f in window["events"][-1]["files"]]
            worlds=[]
            for mask in range(1<<(k-1)):
                top=old.ranking(db,window,window["full"]^mask)
                if len(top)>1 and int(top[1]["file"])==uid:
                    price=sum(len(e["files"]) for j,e in enumerate(window["events"]) if mask>>j&1)
                    worlds.append((price,mask.bit_count(),mask))
            expected=min(worlds,default=None)
            assert row["answer"]==(list(expected) if expected is not None else None)
            assert bool(row["rank_after"])==(expected is not None)
    return dict(prefixes=last,worlds=sum(1<<j for j in range(last)),answers=[observed[k]["answer"] for k in range(1,last+1)])


def check_browser(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        edge=Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
        browser=pw.chromium.launch(headless=True,executable_path=str(edge) if edge.exists() else None)
        try:
            page=browser.new_page(viewport={"width":1100,"height":700})
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto(url+"/diagnose")
            for label,price in (("G1",18),("G4",18),("G5",16)):
                page.get_by_role("button",name="Select the three-way conflict").click()
                page.get_by_text("Incompatible protections",exact=True).wait_for()
                page.get_by_role("button",name="Release "+label,exact=True).click()
                page.get_by_text("Rank 2 is feasible",exact=True).wait_for()
                assert str(price)+" file mentions." in page.locator("#result p").inner_text()
                assert page.locator("tr.target").inner_text().split()[1]=="F5"
            page.locator("#budget").select_option("minimum")
            page.get_by_text("Incompatible protections",exact=True).wait_for()
            page.get_by_role("button",name="Clear selection").click()
            page.get_by_text("Rank 2 is feasible",exact=True).wait_for()
            page.get_by_role("checkbox",name="Protect G4",exact=True).check()
            page.get_by_text("Incompatible protections",exact=True).wait_for()
            page.get_by_role("link",name="Growing memory").click()
            page.get_by_text("Search 1 of 7",exact=True).wait_for()
            for step in range(2,8):
                page.get_by_role("button",name="Next search").click()
                page.get_by_text(f"Search {step} of 7",exact=True).wait_for()
            assert "F5 currently ranks 5"==page.locator("#rank").inner_text()
            assert page.locator("tr.target").inner_text().split()[1]=="F5"
            page.get_by_role("button",name="Previous").click()
            page.get_by_text("Search 6 of 7",exact=True).wait_for()
            page.set_viewport_size({"width":370,"height":700})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and not errors
        finally:
            browser.close()


if __name__=="__main__":
    with temporary_site() as (dbpath,url):
        receipt=sql_checks(dbpath)
        receipt["stream"]=stream_checks(dbpath,url)
        with urlopen(url+"/api/diagnose") as f:
            assert json.load(f)["keep"]==EXAMPLE["core"]
        for query in ("keep=-1","keep=1024","budget=bogus","keep=1&keep=2"):
            try:
                urlopen(url+"/api/diagnose?"+query)
            except HTTPError as error:
                assert error.code==400
            else:
                raise AssertionError(query)
        if "--browser" in sys.argv:
            check_browser(url)
    output=HERE/"verification.json"
    if "--verify" in sys.argv:
        assert json.loads(output.read_bytes())==receipt
    else:
        output.write_bytes((json.dumps(receipt,sort_keys=True,indent=2)+"\n").encode())
    print(receipt)
