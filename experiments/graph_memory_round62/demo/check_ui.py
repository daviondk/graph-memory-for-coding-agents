"""Optional developer check of the extracted local page and the portable Python replay."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
from replay import endpoint, run


def check(keep_images):
    from playwright.sync_api import sync_playwright
    with TemporaryDirectory(prefix="ui-",dir=HERE) as folder:
        root = Path(folder)
        with zipfile.ZipFile(HERE/"candidate.zip") as archive:
            for name in archive.namelist():
                assert Path(name).name == name
            archive.extractall(root)
        cases = json.loads((root/"cases.json").read_bytes())
        count = 0
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width":1280,"height":920},device_scale_factor=1)
            page = ctx.new_page()
            errors, urls = [], []
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("request",lambda req: urls.append(req.url))
            page.goto((root/"index.html").as_uri())
            for case in cases:
                n = case["case"]
                page.locator(f'nav button[data-key="{n}"]').click()
                orig = case["priority"][case["focus"]]
                if n==1 and keep_images:
                    page.screenshot(path=str(HERE/"preview-temporary.png"),full_page=True)
                with endpoint(n,root/"examples.sqlite") as ex:
                    for p in range(33):
                        ref = run(case,p,ex,True)
                        page.locator("#priority").evaluate("(e,p)=>{e.value=p;e.dispatchEvent(new Event('input'))}",p)
                        rank = page.locator("#rank tr").evaluate_all(
                            "(rows)=>rows.map(e=>[Number(e.dataset.id),Number(e.dataset.score)])")
                        ask = page.locator("#affected tr").evaluate_all(
                            "(rows)=>rows.filter(r=>r.querySelector('.asked')).map(r=>Number(r.dataset.id)).sort((a,b)=>a-b)")
                        assert rank==ref["rank"] and ask==ref["targets"]
                        assert page.locator("#wire").inner_text()==str(ref["wire"])+" B"
                        assert page.locator("#bytes").inner_text()==str(ref["sql"].get("posting_bytes",0))+" B"
                        assert page.locator("#mode").inner_text()==("Recorded replay" if p==orig else "Counterfactual priority")
                        count += 1
                page.locator("#reset").click()
                assert int(page.locator("#priority").input_value())==orig
                page.locator("summary").click()
                assert page.locator("#req").is_visible()
                assert page.locator("#req").inner_text()==(case["observed"]["request"] or "No request")
                page.locator("summary").click()
                output = subprocess.check_output([sys.executable,"-B",str(root/"replay.py"),"--case",str(n),"--verify"],
                                                 cwd=root,encoding="utf-8")
                assert json.loads(output)["full_comparison"]["exact"]
            page.set_viewport_size({"width":390,"height":844})
            page.locator('nav button[data-key="1"]').click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#priority").focus()
            page.keyboard.press("Home")
            assert int(page.locator("#priority").input_value())==0
            if keep_images:
                page.screenshot(path=str(HERE/"mobile-temporary.png"),full_page=True)
            assert not errors and all(url.startswith("file:") for url in urls)
            browser.close()
    print(f"{count} browser/SQLite rank, exact candidate set, wire and SQL checks. Three isolated CLI runs; mobile width and keyboard passed.")
    return count


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--keep-previews",action="store_true")
    check(p.parse_args().keep_previews)
