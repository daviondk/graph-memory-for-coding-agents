"""Exercise the local HTTP endpoints and the actual browser witness/retraction controls."""
from collections import Counter,defaultdict
from contextlib import closing
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode,urlsplit
from urllib.request import urlopen
import sys
from app import handler,ThreadingHTTPServer
from database import HERE,create,get_window,open_read,policies,windows


def exact(events,mask):
    total=defaultdict(Fraction);recent={}
    for i,(den,ids) in enumerate(events):
        if mask&(1<<i):
            for j,f in enumerate(ids):
                total[f]+=Fraction(1,den);recent[f]=(i,-j)
    order=sorted(total,key=lambda f:(total[f],recent[f]),reverse=True)
    return order,[str(total[f]) for f in order]


def run(render):
    requests=Counter()
    counts=Counter()
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".test-") as dirname:
        folder=Path(dirname)
        file=folder/"test.sqlite";create(file)
        sqlite_bytes=file.stat().st_size
        class Quiet(handler(file)):
            def log_request(self,code="-",size="-"):
                requests[(urlsplit(self.path).path,code)]+=1
        with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http:
            thread=Thread(target=http.serve_forever,daemon=True);thread.start()
            addr=f"http://127.0.0.1:{http.server_port}"
            def get(route,params=None,status=200):
                req=addr+route+("?"+urlencode(params) if params else "")
                try:
                    with urlopen(req,timeout=8) as response:
                        raw=response.read();code=response.status
                except HTTPError as err:
                    with err:raw=err.read();code=err.code
                assert code==status,(route,code,status)
                return json.loads(raw) if route.startswith("/api") else raw
            try:
                assert b"Replay witness" in get("/")
                cat=get("/api/catalog")
                sessions={(s["run"],s["token"]):s["id"] for s in cat["sessions"]}
                assert len(sessions)==308
                frames={}
                with closing(open_read(file)) as db:
                    for w in windows():
                        sid=sessions[w["run"],w["session"]]
                        for mode,pinned,groups in policies(w):
                            z=get_window(db,sid,w["stop"],mode)
                            assert [(e["width"],list(map(int,e["files"]))) for e in z["events"]]==w["events"]
                            assert z["masks"]==[pinned,*groups]
                            counts["reconstructed_policy_windows"]+=1
                            target=(w["run"],mode)
                            if target not in frames and 2<=len(groups)<=4 and (mode!="grouped" or any(g.bit_count()>1 for g in groups)):
                                frames[target]=(sid,w["stop"],mode)
                assert len(frames)==5
                cases=set(frames.values())|{(s["sid"],s["stop"],s["mode"]) for s in cat["examples"]}
                for sid,stop,mode in sorted(cases):
                    params=dict(sid=sid,stop=stop,mode=mode)
                    z=get("/api/window",params)
                    ev=[(e["width"],e["files"]) for e in z["events"]]
                    worlds=[z["masks"][0]|sum(g for i,g in enumerate(z["masks"][1:]) if (1<<i)&b)
                            for b in range(1<<(len(z["masks"])-1))]
                    sets={m:exact(ev,m) for m in worlds}
                    reachable={o[1] for o,_ in sets.values() if len(o)>1}
                    rawfiles=set(z["names"])
                    for name in sorted(rawfiles):
                        witness=get("/api/query",dict(params,file=name))
                        assert witness["known"] and (witness["witness"] is not None)==(name in reachable)
                        if name in reachable:
                            wm=witness["witness"];assert sets[wm][0][1]==name
                            counts["positive_second_witnesses"]+=1
                        else:
                            counts["unattainable_known_targets"]+=1
                        counts["named_http_queries_against_exhaustive_masks"]+=1
                    target=next(iter(sorted(rawfiles)))
                    for m,(o,scores) in sets.items():
                        out=get("/api/query",dict(params,file=target,mask=m))
                        assert [i["file"] for i in out["ranking"]]==o
                        assert [i["score"] for i in out["ranking"]]==scores
                        assert sorted(out["absent_files"])==sorted(rawfiles-set(o))
                        counts["exact_sql_mask_orders"]+=1
                    absent=get("/api/query",dict(params,file="9223372036854775806"))
                    assert not absent["known"] and absent["rank"] is None and absent["witness"] is None
                    counts["unknown_file_queries"]+=1
                    missing=sorted(rawfiles-set(sets[z["masks"][0]][0]))
                    if missing:
                        erased=get("/api/query",dict(params,file=missing[0],mask=z["masks"][0]))
                        assert erased["known"] and erased["rank"] is None and erased["full_rank"] is not None
                        counts["known_file_withdrawn_from_active_mask"]+=1
                ex=cat["examples"][1];p=dict(sid=ex["sid"],stop=ex["stop"],mode=ex["mode"],file=ex["file"])
                a=get("/api/query",p);b=get("/api/query",dict(p,mask=a["witness"]))
                assert (a["rank"],a["witness"],b["rank"])==(4,11,2)
                for bad in (0,-1,16,9):
                    assert "Invalid mask" in get("/api/query",dict(p,mask=bad),400)["error"]
                assert "Unknown session" in get("/api/window",dict(p,sid=0),404)["error"]
                assert "Unavailable" in get("/api/window",dict(sid=1,stop=1,mode="grouped"),400)["error"]
                log=[dict(path=url,status=status,count=n) for (url,status),n in sorted(requests.items())]
                browser_notes=browser_qa(addr,folder,render)
            finally:
                http.shutdown();thread.join(timeout=3)
    return dict(catalog=cat["stats"],oracle=dict(counts),http_checks=log,browser=browser_notes,
                errors_tested=["missing pinned source","negative mask","beyond window","partial group","unknown session","unavailable mode"],
                proof_example=dict(run=ex["run"],session=ex["session"],stop=ex["stop"],archive_file=ex["file"],
                                   full_rank=a["rank"],witness_mask=a["witness"],witness_rank=b["rank"]),
                sha256={s:sha256((HERE/s).read_bytes()).hexdigest() for s in ["index.html","app.py","database.py"]},
                sqlite_bytes=sqlite_bytes)


def browser_qa(address,folder,render):
    render_dir = folder if "--verify" in sys.argv else HERE
    from playwright.sync_api import sync_playwright
    import os
    temp={"TEMP":str(folder),"TMP":str(folder)}
    errors=[]; foreign=set()
    with sync_playwright() as pw:
        exe=next((str(p) for p in (Path(os.environ.get("PROGRAMFILES(X86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe",
                                 Path(os.environ.get("PROGRAMFILES","C:/Program Files"))/"Google/Chrome/Application/chrome.exe") if p.exists()),None)
        browser=pw.chromium.launch(executable_path=exe,headless=True,env={**os.environ,**temp},
                  args=["--disable-background-networking","--disk-cache-size=1048576","--disable-gpu-shader-disk-cache"])
        try:
            page=browser.new_page(viewport={"width":1280,"height":920},device_scale_factor=1)
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("request",lambda req:foreign.add(urlsplit(req.url).netloc) if not req.url.startswith(address+"/") else None)
            page.goto(address,wait_until="networkidle")
            page.wait_for_function("document.querySelector('#now').textContent==='4'")
            assert page.locator('#sources input').first.is_disabled()
            page.locator("#witness").click(); page.wait_for_function("document.querySelector('#now').textContent==='2'")
            assert page.locator("#mask").text_content()=="Mask 11 of 15"
            if render:page.screenshot(path=str(render_dir/"service-desktop.png"))
            page.locator("#restore").click();page.wait_for_function("document.querySelector('#now').textContent==='4'")
            page.locator('#sources input[data-group="2"]').uncheck()
            page.wait_for_function("document.querySelector('#now').textContent==='2'")
            page.get_by_role("button",name="An independent withdrawal").click()
            page.wait_for_function("document.querySelector('#now').textContent==='3'")
            page.locator("#witness").click();page.wait_for_function("document.querySelector('#now').textContent==='2'")
            assert page.locator("#mask").text_content()=="Mask 5 of 7"
            page.locator("#stop").select_option("1")
            page.wait_for_function("document.querySelector('#mask').textContent==='Mask 1 of 1'")
            page.locator("#target").fill("F3");page.locator("#target").press("Enter")
            page.wait_for_function("document.querySelector('#answer').textContent==='F3 cannot rank second'")
            assert page.locator("#witness").is_disabled()
            page.locator("#target").fill("9223372036854775806");page.locator("#target").press("Enter")
            page.wait_for_function("document.querySelector('#answer').textContent==='File absent from this window'")
            assert page.locator("#witness").is_disabled()
            page.set_viewport_size({"width":390,"height":844})
            page.get_by_role("button",name="A grouped withdrawal").click()
            page.wait_for_function("document.querySelector('#now').textContent==='4'")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not foreign and not errors,(foreign,errors)
        finally:browser.close()
    return dict(desktop="1280x920",mobile="390x844",script_errors=len(errors),external_requests=len(foreign),
                replayed_masks=[11,5],manual_group_withdrawal=True,restored_all=True,known_negative=True,
                absent_target_disabled_witness=True)


if __name__=="__main__":
    result=run("--render" in sys.argv)
    data=(json.dumps(result,indent=2,sort_keys=True)+"\n").encode()
    file=HERE/"verification.json"
    if "--verify" in sys.argv:assert file.read_bytes()==data
    else:file.write_bytes(data)
    print(result)
