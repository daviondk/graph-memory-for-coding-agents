"""Exercise browser controls and escaping boundaries against a live loopback HTTP server."""
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import serve

HERE=Path(__file__).resolve().parent

def run(capture):
    errors=[];unknown=[]
    with ThreadingHTTPServer(("127.0.0.1",0),serve.Handler) as http:
        t=Thread(target=http.serve_forever,daemon=True);t.start()
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(channel="msedge",headless=True)
                page=browser.new_page(viewport={"width":1340,"height":920},device_scale_factor=1)
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.on("request",lambda req: unknown.append(req.url) if urlsplit(req.url).hostname!="127.0.0.1" else None)
                page.goto(f"http://127.0.0.1:{http.server_port}")
                def ready(q,policy="direct_history",off=0,gold=True):
                    page.wait_for_function("""o => {
                      const s=document.body.dataset; return s.loaded===o.q && s.policy===o.policy &&
                      s.off===String(o.off) && s.revealed===String(o.gold);
                    }""",arg=dict(q=q,policy=policy,off=off,gold=gold))
                def target(expected):
                    assert f"current {expected}" in page.locator("#targets .mono").inner_text()
                ready("Mongoose/19",gold=False)
                assert page.locator("#issue option").count()==87
                assert not page.locator("tr.target").count() and not page.locator("#targets").inner_text()
                page.locator("#gold").check();ready("Mongoose/19");target(3)
                page.locator("#policy").select_option("direct");ready("Mongoose/19","direct");target(21)
                page.locator("#policy").select_option("native");ready("Mongoose/19","native");target(19)
                page.get_by_role("button",name="Target outside top 20").click();ready("Mongoose/17");target(5)
                page.locator("#policy").select_option("direct");ready("Mongoose/17","direct");target(3)
                page.locator("#policy").select_option("native");ready("Mongoose/17","native");target(810)
                page.locator("#policy").select_option("direct_history");ready("Mongoose/17");target(5)
                page.get_by_role("checkbox",name="lib/query.js").uncheck();ready("Mongoose/17",off=1);target(812)
                assert page.locator("#contrast").input_value()=="full" and "lib/query.js" in page.locator("#left").inner_text()
                page.get_by_role("button",name="Restore all").click();ready("Mongoose/17");target(5)
                page.get_by_role("button",name="Historical gain").click();ready("Mongoose/19")
                if capture:
                    page.locator("#limit").select_option("5");page.screenshot(path=str(HERE/"preview.png"))
                for i,path in enumerate(("test/common.js","lib/utils.js","lib/query.js"),1):
                    page.get_by_role("checkbox",name=path).uncheck();ready("Mongoose/19",off=i)
                target(19)
                page.get_by_role("button",name="Lost target").click();ready("Express/20");target(13)
                page.locator("#policy").select_option("native");ready("Express/20","native");target(3)
                page.locator("#policy").select_option("direct");ready("Express/20","direct");target(8)
                page.locator("#issue").select_option("Bower/1");ready("Bower/1","direct")
                assert not page.locator("#deps input").count() and "skipped" in page.locator("#readstatus").inner_text()
                page.locator("#limit").select_option("all")
                assert page.locator("#rank tr").count()>100
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not page.locator("#err").inner_text() and not errors and not unknown
                page.get_by_role("link",name="Replay agent navigation").click()
                assert page.locator("#case option").count()==179
                assert "99 / 179" in page.locator("#score").inner_text()
                page.locator("#I").uncheck()
                assert "94 / 179" in page.locator("#score").inner_text()
                page.locator("#S").uncheck()
                assert "72 / 179" in page.locator("#score").inner_text()
                page.locator("#I").check()
                assert "78 / 179" in page.locator("#score").inner_text()
                assert not unknown and not errors
                page.locator("#back").click()
                page.get_by_role("link",name="Replay agent navigation").wait_for()
                result=dict(issues=87,page_errors=errors,external_requests=unknown,mobile_width=390,
                            Mongoose17=dict(native=810,direct=3,history_and_imports=5,withdraw_query_import=812,restored=5),
                            Mongoose19=dict(native=19,direct=21,history_and_imports=3,withdraw_all=19),
                            Express20=dict(native=3,direct=8,history_and_imports=13),
                            unobserved_extension="Bower/1",all_paths_button=True,navigation_cases=179,navigation_scores=[99,94,72,78],return_to_issues=True)
                browser.close()
        finally:http.shutdown();t.join()
    return result

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true");cli.add_argument("--screenshot",action="store_true")
    args=cli.parse_args();result=run(args.screenshot)
    path=HERE/"ui-check.json"
    if args.verify:assert json.loads(path.read_text())==result
    else:path.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n","utf8",newline="\n")
    print(result)
