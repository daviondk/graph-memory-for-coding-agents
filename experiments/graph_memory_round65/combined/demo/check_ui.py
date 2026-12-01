"""Cross-check every interactive ranking in Chromium, including the rendered top five; no server or GPU required."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE=Path(__file__).resolve().parent
MODES=("base","search","imports","combined")


def run(channel, output):
    expected=json.loads(gzip.decompress((HERE/"expected.json.gz").read_bytes()))
    html=HERE/"navigation.html"
    counts=dict.fromkeys(MODES,0)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=channel,headless=True)
        page=browser.new_page(viewport={"width":1430,"height":920})
        requests=[];errors=[]
        page.on("request",lambda req:requests.append(req.url))
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(html.as_uri())
        assert len(page.locator("#case option").all())==179
        assert page.locator("#score").inner_text()=="99 / 179 Hit@3 for this setting"
        assert not page.locator("#back").is_visible() and not page.locator("#gold").is_visible()
        checks=page.evaluate("""() => {
          const {data,evaluateCase}=window.NavigationReplay;const all={};
          const box=document.querySelector('#case'),S=document.querySelector('#S'),I=document.querySelector('#I');
          for(let index=0;index<data.cases.length;index++){
            const c=data.cases[index];all[c.key]={};
            for(const [mode,s,i] of [['base',false,false],['search',true,false],['imports',false,true],['combined',true,true]]){
              S.checked=s;I.checked=i;box.selectedIndex=index;box.dispatchEvent(new Event('change'));
              const out=evaluateCase(c,s,i);
              const visible=Array.from(document.querySelectorAll('#rows tr td:nth-child(3)')).slice(0,5).map(x=>x.textContent);
              const exact=out.firstFive.map(v=>data.paths[v]);
              if(JSON.stringify(visible)!==JSON.stringify(exact))throw Error('wrong DOM ranking');
              all[c.key][mode]={rank:out.rank,firstFive:out.firstFive};
            }
          }
          return all;
        }""")
        assert checks==expected
        for g in checks.values():
            for mode in MODES:
                k=g[mode]["rank"];counts[mode]+=int(0<k<=3)
        assert counts==dict(base=72,search=94,imports=78,combined=99)
        for width,height in ((1430,920),(390,844)):
            page.set_viewport_size({"width":width,"height":height})
            for button in page.locator("#presets button").all():
                button.click()
                assert not page.locator("#gold").is_visible() and page.locator("#gold").text_content()==""
                page.locator("#reveal").click()
                assert page.locator("#gold").is_visible() and " · " in page.locator("#gold").inner_text()
                page.locator("#S").uncheck();page.locator("#I").uncheck()
                assert "72 / 179" in page.locator("#score").inner_text()
                page.locator("#S").check();page.locator("#I").check()
                assert "99 / 179" in page.locator("#score").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#next").click()
                assert not page.locator("#gold").is_visible()
                page.locator("#prev").click()
            page.locator("#case").select_option(index=0)
            assert page.locator("#casecounter").inner_text().startswith("1 of 179")
        browser.close()
        assert not errors and requests==[html.as_uri()],(errors,requests)
    audit=dict(html_sha256=hashlib.sha256(html.read_bytes()).hexdigest(),cases=len(checks),modes=len(MODES),exact_rank_and_top5=4*len(checks),
               hit3=counts,checked_viewports=[1430,390],off_page_requests=0,js_errors=0,hidden_gold_on_selection=True)
    if output:
        (HERE/"qa.json").write_text(json.dumps(audit,indent=2)+"\n",encoding="utf8")
    print(json.dumps(audit))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--channel",default="chrome")
    cli.add_argument("--write",action="store_true")
    args=cli.parse_args()
    run(args.channel,args.write)
