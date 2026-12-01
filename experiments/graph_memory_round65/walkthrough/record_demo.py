"""Record and verify the two genuine screens in the pinned first-read memory demo release."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
DEMO=HERE.parent/"demo"
ARCHIVE=DEMO/"first-read-memory.zip"
PIN="2a74636059a451239e4cd0a0687ca703fb477217eff79938d014535736c9e0cc"
BASE=EXP/"graph_memory_round55/demo_video"
sys.path.insert(0,str(BASE))
import record as media
from capture import POINTER


@contextmanager
def serve(folder):
    proc=subprocess.Popen([sys.executable,"-B","-I","serve.py","--port","0"],cwd=folder,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    try:
        match=re.fullmatch(r"Open (http://127\.0\.0\.1:\d+/) \(Ctrl\+C to stop\)",proc.stdout.readline().strip())
        assert match
        yield match.group(1)
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stdout.close()


def navigation_rank(row,search,imports):
    ranks=[]
    for use,items in ((search,row["search"]),(imports,row["imports"])):
        if use:
            for rank,identifier in items:
                if len(ranks)<2 and rank not in ranks:
                    ranks.append(rank)
    k=row["targetRank"]
    if k<=row["keep"]:
        return k
    if k in ranks:
        return row["keep"]+1+ranks.index(k)
    return k+sum(v>k for v in ranks)


def capture(tmp):
    assert sha256(ARCHIVE.read_bytes()).hexdigest()==PIN
    folder=tmp/"release"
    with ZipFile(ARCHIVE) as z:
        z.extractall(folder)
    frames,states,requests,errors={},{},[],[]
    with serve(folder) as url, sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True)
        version=browser.version
        page=browser.new_page(viewport={"width":media.WIDTH,"height":media.HEIGHT},
                              device_scale_factor=1,reduced_motion="reduce")
        page.add_init_script("("+POINTER+")()")
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r:requests.append(r.url))
        def snap(key,node,y=250,offset=15):
            node.evaluate("(el,y)=>scrollBy(0,el.getBoundingClientRect().top-y)",y)
            box=node.bounding_box()
            assert box and 0<=box["y"]+min(12,box["height"]/2)<media.HEIGHT
            page.mouse.move(box["x"]+min(offset,box["width"]-2),box["y"]+min(12,box["height"]/2),steps=6)
            name=f"{key}-{len(frames.setdefault(key,[]))}.png"
            page.screenshot(path=tmp/name,animations="disabled")
            frames[key].append(name)
        def ready(q,policy,gold,off=0):
            page.wait_for_function("""(s)=>{const d=document.body.dataset;return d.loaded===s[0]&&d.policy===s[1]&&
                d.revealed===String(s[2])&&d.off===String(s[3]);}""",arg=[q,policy,gold,off])
        def update(action,policy,expected,off=0):
            with page.expect_response(lambda r:"/api/replay?" in r.url) as reply:
                action()
            ready("Mongoose/17",policy,True,off)
            data=reply.value.json()
            assert data["q"]=="Mongoose/17" and len(data["evaluation"]["targets"])==1
            target=data["evaluation"]["targets"][0]
            assert target["path"]=="lib/query.js" and target["rank"]==expected and target["native"]==810
            note=page.locator("#targets .mono")
            assert f"current {expected}" in note.inner_text()
            return dict(rank=expected,native=810,path=target["path"],first=data["first"],seen_bytes=data["bytes"],
                        imports=[[d["path"],d["active"]] for d in data["imports"]],
                        in_first_five=data["evaluation"]["found"],policy=policy,revoked=off)
        page.goto(url)
        ready("Mongoose/19","direct_history",False)
        assert page.locator("#issue option").count()==87
        page.get_by_role("button",name="Target outside top 20").click()
        ready("Mongoose/17","direct_history",False)
        page.locator("#policy").select_option("native")
        ready("Mongoose/17","native",False)
        snap("intro",page.locator("h1"),75)
        states["native"]=update(lambda:page.locator("#gold").check(),"native",810)
        page.locator("#limit").select_option("5")
        snap("native",page.locator("#targets .mono"),300,115)
        states["direct"]=update(lambda:page.locator("#policy").select_option("direct"),"direct",3)
        snap("direct",page.locator("#rank tr.target"),390,100)
        states["history"]=update(lambda:page.locator("#policy").select_option("direct_history"),"direct_history",5)
        snap("history",page.locator("#rank tr.target"),408,100)
        toggle=page.get_by_role("checkbox",name="lib/query.js")
        snap("withdraw",toggle,300)
        states["withdraw"]=update(toggle.uncheck,"direct_history",812,1)
        assert ["lib/query.js",False] in states["withdraw"]["imports"]
        snap("withdraw",page.locator("#targets .mono"),300,115)
        page.get_by_role("link",name="Replay agent navigation").click()
        page.locator("#case").wait_for()
        assert page.locator("#case option").count()==179
        data=json.loads(page.locator("#records").text_content())
        assert len(data["cases"])==179
        score=page.locator("#score")
        def set_nav(key,search,imports,target):
            page.locator("#S").set_checked(search)
            page.locator("#I").set_checked(imports)
            assert f"{target} / 179" in score.inner_text()
            hits=sum(0<navigation_rank(row,search,imports)<=3 for row in data["cases"])
            assert hits==target
            index=page.locator("#case").evaluate("el=>el.selectedIndex")
            focus=data["cases"][index]
            states[key]=dict(search=search,imports=imports,top_three=hits,n=len(data["cases"]),
                selected=focus["key"],next_source=data["paths"][focus["target"]],
                next_rank=navigation_rank(focus,search,imports))
            snap(key,score,300,65)
        set_nav("combined",True,True,99)
        set_nav("search",True,False,94)
        set_nav("baseline",False,False,72)
        set_nav("imports",False,True,78)
        set_nav("observed",True,True,99)
        page.locator("#reveal").click()
        truth=page.locator("#gold")
        assert truth.is_visible() and states["observed"]["next_source"] in truth.inner_text()
        assert "rank #"+str(states["observed"]["next_rank"]) in truth.inner_text()
        snap("observed",truth,225,100)
        assert not errors and all(u.startswith(url) for u in requests)
        browser.close()
    return dict(rendered_frames=frames,focus_bounds={}),dict(states=states,browser=version,archive_sha256=PIN,
            request_paths=sorted({urlparse(u).path for u in requests}),external_requests=0,page_errors=errors)


def hashes():
    entry=[HERE/"record_demo.py",HERE/"scenes.json"]
    entry.extend(BASE/x for x in ("record.py","capture.py","speak.ps1"))
    return {f.relative_to(EXP).as_posix():sha256(f.read_bytes().replace(b"\r\n",b"\n")).hexdigest() for f in entry}


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    saved=HERE/"verification.json"
    previous=json.loads(saved.read_bytes()) if args.verify else {}
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    with TemporaryDirectory(prefix="capture-",dir=HERE) as name:
        work=Path(name)
        captured,ui=capture(work)
        voice,spans=media.voice(work,scenes)
        if args.verify:
            assert ui==previous["ui"] and hashes()==previous["inputs"] and voice==previous["voice"]
            timeline=previous["timeline"]
            assert spans==[t["frames"] for t in timeline]
            for key,chapter,line in scenes:
                media.artwork(work,captured["rendered_frames"][key][-1],chapter,line,"final-"+key+".png")
        else:
            encoder=media.run
            def command(*args):
                args=list(args)
                if "-crf" in args:
                    args[args.index("-crf")+1]="12"
                return encoder(*args)
            media.run=command
            try:
                timeline=media.compose(work,HERE,captured,scenes,spans)
            finally:
                media.run=encoder
        proof=media.verify_media(work,HERE,timeline)
        size=int(proof["ffprobe"]["format"]["size"])
        seconds=float(proof["ffprobe"]["format"]["duration"])
        assert size<5_000_000 and 30<=seconds<120 and len(proof["verified_scenes"])==len(scenes)==10
        if args.verify:
            assert all(proof[k]==previous[k] for k in ("file_sha256","captions_sha256","ffprobe"))
        else:
            proof.update(ui=ui,inputs=hashes(),voice=voice,timeline=timeline)
            saved.write_bytes((json.dumps(proof,indent=2,ensure_ascii=False)+"\n").encode())
    print(f"PASS {seconds:g} seconds, {size:,} bytes, ten audiovisual scenes")


if __name__=="__main__":
    main()
