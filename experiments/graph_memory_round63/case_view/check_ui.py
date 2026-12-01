"""Audit the standalone, extracted HTML against external rank files on desktop and mobile."""
import argparse
from hashlib import sha256
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DEFAULT = "46cbbb206ba9c760f4550ec1"


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


BROWSER_AUDIT = """expect => {
    const field = id => document.getElementById(id);
    const choose = (control, value) => {
        control.value = value;
        control.dispatchEvent(new Event('change', {bubbles:true}));
    };
    const ids = [...field('query').options].map(o => o.value);
    const check = (v,reason) => {if (!v) throw Error(reason);};
    const same = (a,b) => JSON.stringify(a)===JSON.stringify(b);
    const overflow = [];
    let states = 0, singles = 0, noAnchor = 0, renderChecks = 0;
    check(ids.length===287 && new Set(ids).size===287, 'case list cardinality');
    check(field('query').value===expect.default,'selected query on load');
    const root=field('query'), state=field('state'), gold=field('gold');
    for (const id of ids) {
        const c=expect.rows[id];
        check(c, 'unknown query '+id);
        choose(root,id);
        check(!gold.checked && field('evaluation').textContent==='' && field('truthHead').hidden,
              'gold leaked across cases '+id);
        check(!document.querySelector('#rank .relevant') && !document.querySelector('#rank td:nth-child(4)'), 'gold leaked in table '+id);
        check(field('anchors').textContent === 'Input anchors: '+(c.anchors.join(', ')||'none provided by the benchmark'), 'anchor mismatch '+id);
        if (!c.anchors.length) {
            noAnchor++;
            check(state.options.length===3 && field('events').textContent.includes('No eligible stored observation'), 'unanchored case '+id);
        }
        const variants = Object.fromEntries([...state.options].map(opt => [opt.value,true]));
        check(same(Object.keys(variants).sort(),Object.keys(c.orders).sort()), 'variant list '+id);
        for (const [mode,order] of Object.entries(c.orders)) {
            choose(state,mode);
            const rendered=[...document.querySelectorAll('#rank tr')];
            const ids=rendered.map(tr => Number(tr.cells[2].textContent)-1);
            const paths=rendered.map(tr => tr.cells[1].textContent);
            check(same(ids,order) && same(paths,order.map(i => c.paths[i])) && rendered.length===20, 'rank mismatch '+id+' '+mode);
            check(rendered.every((tr,i) => Number(tr.cells[0].textContent)===i+1),'position column '+id);
            check(rendered.every((tr,i) => tr.classList.contains('cut')===(i===4)), 'cutoff '+id);
            states++;
            if (!['full','all','native'].includes(mode)) singles++;
            const w=document.documentElement.scrollWidth;
            if(w>innerWidth && overflow.length<12) overflow.push({id,mode,w,viewport:innerWidth});
            renderChecks+=rendered.length;
        }
        choose(state,'full');
        gold.click();
        check(!field('truthHead').hidden && gold.checked, 'cannot reveal labels '+id);
        const rendered=[...document.querySelectorAll('#rank tr')];
        check(rendered.every((tr,i) => tr.cells.length===4 &&
              (tr.cells[3].textContent==='Yes')===c.gold.includes(c.orders.full[i]) &&
              tr.classList.contains('relevant')===c.gold.includes(c.orders.full[i])), 'wrong gold '+id);
        const hits=c.orders.full.slice(0,5).filter(i=>c.gold.includes(i)).length;
        check(field('evaluation').textContent==='Top five cover '+hits+' of '+c.gsize+' relevant file'+(c.gsize===1?'':'s')+'.', 'wrong denominator '+id);
        for (const d of field('events').querySelectorAll('details')) d.open=true;
        const w=document.documentElement.scrollWidth;
        if(w>innerWidth && overflow.length<12) overflow.push({id,mode:'details/gold',w,viewport:innerWidth});
    }
    choose(root,expect.default);
    check(field('anchors').textContent==='Input anchors: gin.go','default anchor');
    const sample={};
    for (const mode of ['full','all','native']) {
        choose(state,mode);
        const table=[...document.querySelectorAll('#rank tr')];
        sample[mode] = table.findIndex(tr => tr.cells[1].textContent==='routes_test.go')+1;
    }
    check(same(sample,{full:1,all:13,native:12}),'default ranks '+JSON.stringify(sample));
    gold.click();gold.click();
    check(field('truthHead').hidden && !gold.checked && !field('evaluation').textContent, 're-hide gold');
    check(!overflow.length,'page exceeds viewport '+JSON.stringify(overflow));
    check(noAnchor===101 && singles===280 && states===1141,'coverage');
    return {queries:ids.length,states,individual_retractions:singles,rendered_rows:renderChecks,no_anchor:noAnchor,default_ranks:sample};
}"""


def expected():
    variants = read(HERE / "orders.json.gz")
    original = read(HERE.parent / "path_control/ranks.json.gz")
    inputs = read(HERE.parent / "dense_transfer/inputs.json.gz")
    labels = read(HERE.parent / "dense_transfer/labels.json.gz")["observations"]
    assert inputs.keys() == variants.keys() == original.keys() == labels.keys()
    return dict(default=DEFAULT, rows={
        q: dict(orders=dict(variants[q],full=original[q]["path_history"],native=original[q]["native"]),
                anchors=inputs[q]["anchors"], paths=inputs[q]["paths"],
                gold=labels[q]["inside"], gsize=labels[q]["gold_size"])
        for q in inputs
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("msedge","chrome","chromium"), default="msedge")
    parser.add_argument("--record",action="store_true")
    args = parser.parse_args()
    bundle = HERE/"graph-evidence.zip"
    proof = dict(archive_sha256=sha256(bundle.read_bytes()).hexdigest(),protocol="file://",
                 channel=args.channel, viewports={})
    with TemporaryDirectory(dir=HERE) as tmp, zipfile.ZipFile(bundle) as archive, sync_playwright() as pw:
        assert archive.namelist()==["graph-evidence.html"] and archive.testzip() is None
        archive.extractall(tmp)
        local = (Path(tmp)/"graph-evidence.html").resolve().as_uri()
        browser = pw.chromium.launch(channel=args.channel,headless=True)
        proof["browser_version"] = browser.version
        oracle = expected()
        for width,height in ((1280,920),(390,844)):
            page = browser.new_page(viewport={"width":width,"height":height})
            errors, urls = [], []
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("request",lambda r: urls.append(r.url))
            page.goto(local)
            result=page.evaluate(BROWSER_AUDIT,oracle)
            assert not errors,errors
            assert urls==[local],urls
            result.update(external_requests=0,horizontal_overflow=0)
            proof["viewports"][f"{width}x{height}"]=result
            page.close()
        browser.close()
    if args.record:
        (HERE/"ui-check.json").write_bytes((json.dumps(proof,indent=2)+"\n").encode())
    print(json.dumps(proof))


if __name__=="__main__":
    main()
