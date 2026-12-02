"""Verify the fixtures and localhost server. --browser exercises the interactive controls in Edge."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from engine import ARCHIVE,HERE,MASK,MODES,address,evaluate,fixture,wide
from serve import server


def archive_source():
    sys.path.insert(0,str(HERE.parents[1]/"graph_memory_round83/provenance"))
    import cursor_reads
    selected=[(t,p,rows[ARCHIVE["source"]]) for sid,t,p,rows in cursor_reads.sessions("CursorRead1")
              if sid==ARCHIVE["session"]]
    assert len(selected)==1
    t,p,source=selected[0]
    assert (t,p,list(source.paths),list(map(list,source.queries)))==(
        ARCHIVE["task"],ARCHIVE["project"],ARCHIVE["paths"],ARCHIVE["reads"])
    assert (96,32) in source.queries and (112,33) in source.queries


def checks(base):
    def fetch(args):
        with urlopen(base+"/api?"+urlencode(args)) as reply:
            return json.load(reply)
    total=0
    for name in ("archive","collision"):
        words,_=fixture(name)
        for q in sorted({*words,0,MASK,*(w^(1<<48) for w in words),
                         *(words[0]^n for n in range(256))}):
            for mode in MODES:
                r=evaluate(mode,words,q)
                assert r["answer"]==([address(w) for w in words] if q in words else [])
                width=r["width"]
                widths=width if isinstance(width,tuple) else (width,)*5
                positions=[i for i,(w,n) in enumerate(zip(words,widths)) if ((q^w)&((1<<n)-1))==0]
                assert r["matching"]==positions and r["sql"]==int(bool(positions))
                assert r["sketch_bytes"]==26 and r["payload_bytes"]==len(bytes.fromhex(r["payload_hex"] or ""))
                assert r["model_bytes"]==16*r["sql"]+r["payload_bytes"]
                total+=1
        for preset in ("hit","miss","false"):
            d=fetch({"source":name,"probe":preset})
            plans=d["methods"]
            assert d["adaptive_steps"][-1]["bits"]==(8 if name=="archive" else 5)
            assert [r["sql"] for r in plans]==([1,0,0,0] if preset=="miss" else [1,1,1,1])
            assert [r["payload_bytes"] for r in plans]==([1,1,1,6] if preset=="hit" else [0]*4)
            assert all(len(r["answer"])==(5 if preset=="hit" else 0) for r in plans)
    assert fetch({"source":"archive","q":"0x0"})["query"]=="0000000000000"
    for path in ("/api?q=-1","/api?q=10000000000000","/api?source=other","/api?probe=other",
                 "/api?q=1&probe=hit","/api?q=1&q=2"):
        try:
            urlopen(base+path)
        except HTTPError as exc:
            assert exc.code==400
        else:
            raise AssertionError(path)
    return total


def browser(base,channel,capture):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel or None)
        for width,height in ((1280,950),(390,844)):
            page=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto(base)
            def wait(source,query,mode):
                page.locator(f'body[data-ready="{source}/{query}/{mode}"]').wait_for()
            for source in ("archive","collision"):
                if source!="archive":
                    page.select_option("#source",source)
                for preset in ("hit","miss","false"):
                    page.locator(f'[data-probe="{preset}"]').click()
                    for mode in ("Adaptive","Xor","Fixed5","Partial","Adaptive"):
                        page.select_option("#mode",mode)
                        wait(source,preset,mode)
                        assert page.locator("#answer li").count()==(5 if preset=="hit" else 0)
                        cells=page.locator(f'tr[data-method="{mode}"] td').all_inner_texts()
                        expected_sql=int(preset!="miss" or mode=="Xor")
                        assert cells[1]=="26 B" and cells[4]==str(expected_sql)
                        assert page.locator("#depth").inner_text()==("8 bits" if source=="archive" else "5 bits")
                        if preset=="miss" and mode!="Xor":
                            assert page.locator(".slot[data-match=true]").count()==0
                    if source=="archive" and preset=="miss" and width==1280 and capture:
                        from PIL import Image
                        img=Image.open(BytesIO(page.screenshot(full_page=True)))
                        img.save(capture,quality=90)
            page.locator("#custom input").fill("0xfffffffffffff")
            page.locator("#custom button").click()
            wait("collision","custom","Adaptive")
            assert page.locator("#query").inner_text()=="0xfffffffffffff"
            page.locator("#custom input").fill("wrong")
            page.locator("#custom button").click()
            page.locator("#error:visible").wait_for()
            assert "hexadecimal" in page.locator("#error").inner_text()
            page.locator("summary").click()
            assert page.locator("details").get_attribute("open") is not None
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors,errors
            page.close()
        browser.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="explicit spelling of the default check")
    cli.add_argument("--browser",action="store_true")
    cli.add_argument("--channel",default="msedge")
    cli.add_argument("--capture",type=Path,help="optional WebP or PNG of the archived local-miss example")
    args=cli.parse_args()
    if not __debug__ or args.capture and not args.browser:
        cli.error("use normal Python; --capture requires --browser")
    archive_source()
    with server(0) as http:
        t=threading.Thread(target=http.serve_forever,daemon=True)
        t.start()
        base=f"http://127.0.0.1:{http.server_port}"
        try:
            n=checks(base)
            if args.browser:
                browser(base,args.channel,args.capture)
        finally:
            http.shutdown()
            t.join()
    print(f"Verified the archived source, {n} literal target/method checks, six preset HTTP receipts"
          +(" and two browser viewports." if args.browser else "."))

