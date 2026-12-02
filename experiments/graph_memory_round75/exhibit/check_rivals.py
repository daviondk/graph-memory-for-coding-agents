"""Verify the comparison screen, the two archive examples and the generic rank-two API."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
from itertools import combinations
import json
from math import lcm
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright
from check_guidance import fetch
from serve import HERE, ThreadingHTTPServer, archive, handler, open_read, get_window


def oracle(window, file, mask):
    """Rebuild the order and compare pairs with integer vote units and physical event rows."""
    events=window["events"]
    unit=lcm(*(e["width"] for e in events))
    scores=Counter()
    latest={}
    for i,e in enumerate(events):
        if mask & (1<<i):
            for position,raw in enumerate(e["files"]):
                scores[raw]+=unit//e["width"]
                latest[raw]=i,-position
    order=sorted(scores,key=lambda raw:(scores[raw],latest[raw]),reverse=True)
    if file not in order:
        return None,[],[]
    rank=order.index(file)+1
    if rank==2 or len(order)<2:
        return rank,[],[]
    groups=[g for g in window["masks"][1:] if (g&mask)==g]
    contents={g:{x for i,e in enumerate(events) if (1<<i)&g for x in e["files"]} for g in groups}
    pairs=combinations(order[:rank-1],2) if rank>2 else [(file,)]
    best=None
    for pair in pairs:
        touched=[g for g in groups if any(x in contents[g] for x in pair)]
        if best is None or len(touched)<len(best[1]):
            best=pair,touched
    return rank,list(best[0]),best[1]


def all_masks(window):
    values=[window["masks"][0]]
    for g in window["masks"][1:]:
        values+=[v|g for v in values]
    return values


def check_api(db,host,examples):
    counts=Counter()
    for sid,stop,mode in ((3,3,"independent"),(107,4,"grouped")):
        w=get_window(db,sid,stop,mode)
        for mask in all_masks(w):
            for file in [*w["names"],"-"]:
                if file=="-":
                    file=str(max(map(int,w["names"]))+1)
                query=dict(sid=sid,stop=stop,mode=mode,mask=mask,file=file,k=2,strategy="minimum_pair")
                out=fetch(host,urlencode(query))
                rank,chosen,moves=oracle(w,file,mask)
                assert (out["rank"],[r["file"] for r in out["compared_files"]],[g["mask"] for g in out["groups"]])==(rank,chosen,moves)
                counts[mode]+=1
    scene={}
    for name,e in examples.items():
        run,mode,token,stop=e["window"]
        sid=db.execute("SELECT id FROM session WHERE run=? AND token=?",(run,token)).fetchone()[0]
        w=get_window(db,sid,stop,mode)
        point=e["first_strictly_smaller"]
        def bits(group_mask):
            return sum(g for i,g in enumerate(e["free_groups"]) if group_mask & (1<<i))
        mask=w["full"] ^ bits(point["removed_mask"])
        q=dict(sid=sid,stop=stop,mode=mode,mask=mask,file=str(e["target"]),k=2)
        old=fetch(host,urlencode(q))
        new=fetch(host,urlencode(dict(q,strategy="minimum_pair")))
        rank,pair,groups=oracle(w,q["file"],mask)
        assert rank==new["rank"]==point["rank"]
        assert pair==list(map(str,point["pair"]))==[r["file"] for r in new["compared_files"]]
        assert [r["rank"] for r in new["compared_files"]]==point["pair_ranks"]
        assert groups==[g["mask"] for g in new["groups"]]
        assert sum(groups)==bits(point["chosen_mask"])
        assert [r["file"] for r in old["compared_files"]]==list(map(str,point["leaders"]))
        assert sum(g["mask"] for g in old["groups"])==bits(point["leading_mask"])
        children=set(groups)|{g["mask"] for g in old["groups"]}
        for g in children:
            next_mask=mask&~g
            child=fetch(host,urlencode(dict(q,mask=next_mask,strategy="minimum_pair")))
            r,files,links=oracle(w,q["file"],next_mask)
            assert (child["rank"],[f["file"] for f in child["compared_files"]],[h["mask"] for h in child["groups"]])==(r,files,links)
        # A fixed target and two fixed competitors suffice to prove the F45 case throughout
        # all 8192 worlds. For the other example there are only 64 possible worlds to enumerate.
        if name=="largest_gain":
            pinned=w["masks"][0]
            for f in pair+[q["file"]]:
                assert all(not ((1<<i)&~pinned) for i,event in enumerate(w["events"]) if f in event["files"])
            fixed_rank,fixed_ahead,fixed_moves=oracle(w,q["file"],pinned)
            assert fixed_rank>2 and set(fixed_ahead)==set(pair) and not fixed_moves
        else:
            assert all(oracle(w,q["file"],m)[0]!=2 for m in all_masks(w))
        scene[name]=dict(sid=sid,mask=mask,raw=q["file"],rank=rank,pair=pair,pair_ranks=point["pair_ranks"],
                         from_leaders=old["groups"],from_pair=new["groups"],children_checked=len(children),
                         worlds=1<<(len(w["masks"])-1),global_minimum=e["row"][1])
    q=dict(sid=3,stop=3,mode="independent",mask=7,file="8",k=2,strategy="minimum_pair")
    for invalid in [urlencode(dict(q,k=3)),urlencode(dict(q,k=1)),urlencode(dict(q,strategy="bogus")),urlencode(q)+"&strategy=leaders"]:
        fetch(host,invalid,400)
    return dict(other_queries_by_mode=dict(counts),invalid_queries=4,case_checks=scene)


def browser_check(host):
    errors,scenes=[],{}
    with TemporaryDirectory(dir=HERE) as tmp,sync_playwright() as pw:
        exe=Path(os.environ.get("PROGRAMFILES(X86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
        with pw.chromium.launch(headless=True,executable_path=str(exe) if exe.exists() else None,
                                env={**os.environ,"TEMP":tmp,"TMP":tmp},args=["--disable-background-networking","--disk-cache-size=1048576"]) as browser:
            for width in (1140,390):
                page=browser.new_page(viewport={"width":width,"height":864})
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda req:None if req.url.startswith(host+"/") else errors.append(req.url))
                def at(key,mask):
                    page.wait_for_function(f"document.body.dataset.case==='{key}' && document.body.dataset.mask==='{mask}'")
                    assert not page.locator("#error").inner_text()
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.goto(host+"/rivals");at("gain",16383)
                assert page.locator("#headline").inner_text()=="F45 is ranked 26"
                assert page.locator("#minimum_pair .pill").all_text_contents()==["F43 · rank 24","F44 · rank 25"]
                assert page.locator("#leaders .pill").all_text_contents()==["F36 · rank 1","F33 · rank 2"]
                assert page.locator("#leaders button").count()==4 and page.locator("#minimum_pair button").count()==0
                assert "unreachable" in page.locator("#summary").inner_text()
                assert page.locator("tr.pinned").inner_text().split()==["E14","Pinned","F43","#1","·","F44","#2","·","F45","#4"]
                assert "strategy=minimum_pair" in page.locator("#minimum_pair a").get_attribute("href")
                page.locator("#leaders button").first.click();at("gain",16319)
                page.go_back();at("gain",16383)
                page.locator("#case").select_option("loss");at("loss",123)
                assert page.locator("#headline").inner_text()=="F8 is ranked 5"
                assert page.locator("#minimum_pair .pill").all_text_contents()==["F6 · rank 3","F7 · rank 4"]
                assert page.locator("#leaders button").count()==3 and page.locator("#minimum_pair button").count()==2
                page.locator("summary").click()
                assert "visited 22 states" in page.locator("#visits").inner_text() and "visited 35" in page.locator("#visits").inner_text()
                page.locator("#minimum_pair button").first.click();at("loss",121)
                page.reload();at("loss",121)
                page.locator("#reset").click();at("loss",123)
                assert not page.locator("#raw-window").get_attribute("href").startswith("http")
                scenes[str(width)]=["gain/16383","gain/16319","gain/16383","loss/123","loss/121","loss/121","loss/123"]
                page.close()
    assert not errors,errors
    return dict(views=scenes,foreign_requests_and_js_errors=len(errors))


def run():
    examples=json.loads((HERE.parent/"rivals/examples.json").read_bytes())
    with archive(None) as archive_path,closing(open_read(archive_path)) as db:
        class Quiet(handler(archive_path)):
            def log_message(self,*_): pass
        with ThreadingHTTPServer(("127.0.0.1",0),Quiet) as http:
            host=f"http://127.0.0.1:{http.server_port}"
            thread=Thread(target=http.serve_forever,daemon=True);thread.start()
            try: result=dict(api=check_api(db,host,examples),browser=browser_check(host))
            finally: http.shutdown();thread.join()
    result["page_sha256"]=sha256((HERE/"rivals.html").read_bytes()).hexdigest()
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=run()
    file=HERE/"rivals-verification.json"
    encoded=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if args.verify: assert file.read_bytes()==encoded
    else: file.write_bytes(encoded)
    print(result["api"]["other_queries_by_mode"],result["browser"])
