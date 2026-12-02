"""Exercise the actual extracted local web app and compare every rendered ranking to full-pool Python grades."""
import argparse
import gzip
from hashlib import sha256
import json
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from package import ARCHIVE,HERE,serve_extracted

JS="""() => {
  const N=window.NavigationReplay, by=id=>document.getElementById(id);
  const out={};
  for(const key of ['old','new']){
    const p=N.panels[key];out[key]={}; by('panel').value=key;by('panel').dispatchEvent(new Event('change'));
    if(by('case').length!==p.cases.length)throw Error('wrong panel length');
    for(let i=0;i<p.cases.length;i++){
      const c=p.cases[i];let result={};out[key][c.key]=result;
      for(const s of ['off','fresh','retained'])for(const a of ['off','real','fake']){
        by('S').value=s;by('I').value=a;by('case').selectedIndex=i;by('case').dispatchEvent(new Event('change'));
        const r=N.evaluateCase(c,s,a);
        const first=Array.from(by('rows').querySelectorAll('td:nth-child(3)')).slice(0,5).map(x=>x.textContent);
        if(JSON.stringify(first)!==JSON.stringify(r.firstFive.map(v=>p.paths[v])))throw Error('wrong visible candidates');
        if(!by('gold').hidden||by('gold').textContent!=='')throw Error('revealed before requested');
        by('reveal').click();
        const text=by('gold').textContent, expectedRank=r.rank?'rank #'+r.rank:'absent from candidate pool';
        if(by('gold').hidden||!text.includes(p.paths[c.target]+' · ')||!text.includes(expectedRank))throw Error('wrong target');
        result[s+'_'+a]={rank:r.rank,firstFive:r.firstFive};
      }
    }
  }
  return out;
}"""

def run():
    expected=json.loads(gzip.decompress((HERE/"expected.json.gz").read_bytes()))
    requests=[];errors=[]
    with serve_extracted() as url,sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        page=browser.new_page(viewport={"width":1430,"height":920})
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r:requests.append(r.url))
        page.goto(url)
        assert page.title()
        page.get_by_role("link",name="Replay agent navigation").click()
        assert page.locator("#panel").input_value()=="new"
        assert "101 / 175" in page.locator("#score").inner_text()
        assert "2,481" in page.locator("#storage").inner_text() and "300" in page.locator("#storage").inner_text()
        page.locator("#cf summary").click()
        assert "[1, 9, 14] · Reconstructed: [1, 2, 3]" in page.locator("#cf-result").inner_text()
        assert "at 14 steps" in page.locator("#cf-totals").inner_text()
        page.locator("#record").select_option("complete")
        assert "[1, 9, 14] · Reconstructed: [1, 9, 14]" in page.locator("#cf-result").inner_text()
        page.locator("#record").select_option("joint");page.locator("#mask").select_option("3")
        assert "[1, 909, 890] · Reconstructed: [1, 909, 890]" in page.locator("#cf-result").inner_text()
        page.locator("#cf summary").click()
        calculated=page.evaluate(JS)
        assert calculated==expected
        summary={k:{mode:sum(0<v[mode]["rank"]<=3 for v in rows.values()) for mode in next(iter(rows.values()))}
                 for k,rows in calculated.items()}
        for viewport in ({"width":1430,"height":920},{"width":390,"height":844}):
            page.set_viewport_size(viewport)
            for key,rows in expected.items():
                page.locator("#panel").select_option(key)
                for btn in page.locator("#presets button").all():
                    btn.click()
                    page.locator("#reveal").click()
                    assert page.locator("#gold").is_visible()
                    page.locator("#next").click()
                    assert not page.locator("#gold").is_visible()
                    page.locator("#prev").click()
                for s in ("off","fresh","retained"):
                    for i in ("off","real","fake"):
                        page.locator("#S").select_option(s)
                        page.locator("#I").select_option(i)
                        assert page.locator("#score").inner_text().startswith(f"{summary[key][s+'_'+i]} / {len(rows)} ")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#back").click()
        assert "First-read memory" in page.locator("h1").inner_text()
        assert not errors and all(urlparse(req).netloc==urlparse(url).netloc for req in requests)
        browser.close()
    return dict(bundle_sha256=sha256(ARCHIVE.read_bytes()).hexdigest(),bundle_bytes=ARCHIVE.stat().st_size,
                html_sha256=sha256((HERE/"navigation.html").read_bytes()).hexdigest(),hit3=summary,
                rendered_decisions=sum(len(v)*9 for v in expected.values()),viewports=[1430,390],off_origin_requests=0,
                javascript_errors=0,counterfactual_example_checked=True,hidden_targets_checked=True,verified_target_and_first_five=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    result=run()
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"qa.json"
    if args.verify:
        assert file.read_bytes()==data
    else:
        file.write_bytes(data)
    print(result)
