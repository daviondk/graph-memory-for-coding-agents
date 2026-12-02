"""Verify every conditioned point answer; independently replay the selected example in SQLite."""
from collections import Counter
from contextlib import closing
import gzip
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

from serve import HERE,api,archive,get_window,handler,open_read,ranking,solve
sys.path.insert(0,str(HERE.parent/"pins"))
from study import bits,census,encode_weights,read,subset_table


def all_answers():
    recorded={(r["family"],tuple(r["window"])):r["rows"] for r in read(HERE.parent/"pins/answers.json.gz")}
    totals=Counter()
    for fam,window,task,session,events,fixed,groups,targets in census():
        rows=recorded.get((fam,tuple(window)),[])
        if not rows:continue
        _,cost=encode_weights(events,groups)
        for target,base,answers in rows:
            pins=subset_table(bits(base))
            assert len(pins)==len(answers)
            for pin,expected in zip(pins,answers):
                a=solve(events,fixed,groups,target,pin)
                if expected is None:assert a is None
                else:assert a==dict(removed=expected,cost=cost[expected],length=expected.bit_count())
                totals[fam]+=1
    return totals


def full_example(dbpath):
    reply=api(dbpath)
    ex=json.loads((HERE.parent/"pins/example.json").read_bytes())
    original=reply(0,10,"independent",14,0)
    assert original["original_rank"]==16 and original["alias"]==14
    with closing(open_read(dbpath)) as db:
        w=get_window(db,original["sid"],10,"independent")
        assert w["session"]==ex["window"][2] and w["masks"]==[ex["fixed"],*ex["groups"]]
        worlds=[]
        for mask,events_removed in enumerate(subset_table(ex["groups"])):
            result=ranking(db,w,w["full"]^events_removed)
            if len(result)>1 and result[1]["alias"]==14:
                worlds.append((sum(c for i,c in enumerate(ex["weights"]) if mask>>i&1),mask.bit_count(),mask))
    for pinned,expected in zip(ex["pins"],ex["answers"]):
        sql=min((v for v in worlds if v[-1]&pinned==0),default=None)
        a=reply(0,10,"independent",14,pinned)["answer"]
        assert (a is None)==(expected is None)==(sql is None)
        if a: assert (a["cost"],a["length"],a["removed"])==sql and a["removed"]==expected
    return dict(sql_worlds=1<<len(ex["groups"]),rank_two_worlds=len(worlds),pin_sets=len(ex["pins"]))


def web(dbpath,browser):
    with ThreadingHTTPServer(("127.0.0.1",0),handler(dbpath)) as server:
        th=threading.Thread(target=server.serve_forever,daemon=True)
        th.start()
        root="http://127.0.0.1:"+str(server.server_port)
        try:
            for endpoint in ("/pins","/cost","/case","/rivals","/api/catalog"):
                with urlopen(root+endpoint) as r:assert r.status==200
            try:urlopen(root+"/api/pins?keep=512")
            except HTTPError as e:assert e.code==400
            else:raise AssertionError("Invalid pin accepted")
            if browser:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    edge=Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
                    b=pw.chromium.launch(headless=True,executable_path=str(edge) if edge.exists() else None)
                    try:
                        page=b.new_page(viewport={"width":1100,"height":700})
                        errors=[]
                        page.on("pageerror",lambda e: errors.append(str(e)))
                        page.goto(root+"/pins")
                        page.get_by_text("19 file mentions",exact=True).wait_for()
                        for label,expected in [("Keep G4","G4"),("Keep G6","G6")]:
                            page.get_by_role("button",name=label,exact=True).click()
                            page.get_by_text("Same minimum cost with "+expected+" kept.",exact=True).wait_for()
                            assert page.locator("tr.target").inner_text().split()[1]=="F14"
                        page.get_by_role("button",name="Keep both").click()
                        page.get_by_text("Rank 2 is unreachable",exact=True).wait_for()
                        page.get_by_role("button",name="Reset").click()
                        page.get_by_text("19 file mentions",exact=True).wait_for()
                        page.get_by_role("checkbox",name="Keep G7",exact=True).check()
                        page.get_by_text("25 file mentions",exact=True).wait_for()
                        page.set_viewport_size({"width":370,"height":700})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and not errors
                    finally:b.close()
        finally:server.shutdown();th.join()


if __name__=="__main__":
    tally=all_answers()
    with archive(None) as dbpath:
        checks=full_example(dbpath)
        web(dbpath,"--browser" in sys.argv)
    data=dict(conditional_sparse_answers=tally,**checks)
    raw=(json.dumps(data,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"verification.json"
    if "--verify" in sys.argv:assert file.read_bytes()==raw
    else:file.write_bytes(raw)
    print(data)
