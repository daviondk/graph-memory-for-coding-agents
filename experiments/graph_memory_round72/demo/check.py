"""Independent Fraction oracle, real DOM interactions and two offline browser viewports."""
from collections import defaultdict, Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from PIL import Image,ImageChops

HERE=Path(__file__).resolve().parent
HTML=HERE/"exact-position.html"


def ranking(rows,mask,cut=False):
    votes=defaultdict(Fraction)
    recency={}
    for i,rs in enumerate(rows):
        if not (mask>>i)&1:
            continue
        for pos,p in enumerate(rs[:3] if cut else rs):
            votes[p]+=Fraction(1,len(rs))
            recency[p]=(-i,pos)
    return sorted(votes,key=lambda p:(-votes[p],recency[p]))


def vectors(scenes):
    tests=[]
    for i,scene in enumerate(scenes):
        rows=scene["events"]
        n=len(rows)
        orders={m:ranking(rows,m) for m in range(1<<n)}
        cut={m:ranking(rows,m,True)[:3] for m in range(1<<n)}
        paths=sorted({p for ids in rows for p in ids})
        assert paths==list(range(1,len(scene["ids"])+1))
        for first in range(n):
            suffix=(1<<n)-(1<<first)
            for pins in range(1<<n):
                if pins&~suffix:
                    continue
                legal=[m for m in orders if (m&~suffix)==0 and (m&pins)==pins]
                for p in paths:
                    positions={}
                    absent=0
                    for mask in legal:
                        seq=orders[mask]
                        if p in seq:
                            positions.setdefault(seq.index(p)+1,mask)
                        else:
                            absent+=1
                    states=[[m,orders[m][:3],cut[m],orders[m].index(p)+1 if p in orders[m] else 0] for m in legal]
                    tests.append(dict(scene=i,n=n,first=first,pins=pins,p=p,absent=absent,slots={str(k):v for k,v in positions.items()},states=states))
    return tests


DRIVER=r"""(cases) => {
 const byId=id=>document.getElementById(id);
 const pick=(id,v)=>{const a=byId(id);a.value=String(v);a.dispatchEvent(new Event('change',{bubbles:true}));};
 const ctrl=(type,i)=>document.querySelector('[aria-label="'+type+' search '+(i+1)+'"]');
 const maskOf=(kind,n)=>Array.from({length:n},(_,i)=>(ctrl(kind,i).checked?1:0)<<i).reduce((a,b)=>a|b,0);
 const fmt=rs=>rs.length?rs.map(p=>'F'+p).join(' → '):'Empty';
 const check=(v,why)=>{if(!v)throw Error(why);};
 const set=(kind,mask,n)=>{for(let i=0;i<n;i++){const c=ctrl(kind,i), desired=Boolean(mask&(1<<i));
   if(c.checked!==desired){check(!c.disabled,'disabled change');c.click();}}};
 let slots=0, flags=0, states=0;
 for(const t of cases) {
    pick('scene',t.scene);pick('start',t.first);pick('file',t.p);
    set('Pin',t.pins,t.n);
    const checkState=m=>{
      const row=t.states.find(r=>r[0]===m); check(!!row,'nonlegal witness');
      const [_,full,cut,pos]=row;
      check(byId('raw').textContent===fmt(full)&&byId('hot').textContent===fmt(full)&&byId('naive').textContent===fmt(cut),'rank mismatch');
      check(byId('naive').classList.contains('mismatch')===(fmt(full)!==fmt(cut)),'warning');
      check(byId('position').textContent===(pos?'F'+t.p+' currently ranks '+pos+'.':'F'+t.p+' is absent from the active history.'),'file rank');
    };
    for(const row of t.states){
      set('Keep',row[0],t.n);check(maskOf('Keep',t.n)===row[0],'active');checkState(row[0]);states++;
      for(let i=0;i<t.n;i++){
       check(ctrl('Keep',i).disabled===(i<t.first||!!(t.pins&(1<<i))),'keep lock');
       check(ctrl('Pin',i).disabled===(i<t.first),'pin lock');flags+=2;
      }
    }
    const scope=byId('scope').textContent;
    check(scope.startsWith('F'+t.p+' across '+t.states.length+' legal state')&&scope.includes('Absent in '+t.absent+'.'),'scope');
    const max=Math.max(3,...Object.keys(t.slots).map(Number));
    check(byId('slots').children.length===max,'position count');
    for(let j=1;j<=max;j++){
      const before=maskOf('Keep',t.n), expected=t.slots[String(j)], b=byId('slots').children[j-1];
      check(b.dataset.possible===String(expected!==undefined),'position availability');
      b.click();
      const after=maskOf('Keep',t.n);
      check(after===(expected===undefined?before:expected),'witness active mask');
      check(maskOf('Pin',t.n)===t.pins,'pin preservation');
      check(byId('slots').children[j-1].getAttribute('aria-pressed')==='true','pressed');
      check(byId('note').textContent.includes(expected===undefined?'unavailable':'ranks '+j+'.'),'witness note');
      checkState(after);slots++;
    }
 }
 return {scopes:cases.length,active_states:states,witness_buttons:slots,checkbox_states:flags};
}"""


def verify_pixels(old,new):
    a=Image.open(old).convert("RGB")
    b=Image.open(new).convert("RGB")
    assert a.size==b.size
    diff=ImageChops.difference(a,b)
    # Allow small platform rasterization differences and small text-rendering shifts.
    different=sum(n for i,n in enumerate(diff.convert("L").histogram()) if i>15)
    assert different/(a.width*a.height)<.012


def main():
    verify="--verify" in sys.argv
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    cases=vectors(scenes)
    out={}
    with TemporaryDirectory(dir=HERE) as tmp,sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True)
        for label,width,height in (("desktop",1280,800),("mobile",390,844)):
            ctx=browser.new_context(viewport=dict(width=width,height=height),offline=True,reduced_motion="reduce")
            page=ctx.new_page()
            errors=[]
            req=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.on("request",lambda r:req.append(r.url))
            page.goto(HTML.as_uri())
            assert page.locator("#scene option").count()==3
            totals=Counter()
            for i,s in enumerate(scenes):
                page.locator("#scene").select_option(str(i))
                expected=ranking(s["events"],s["mask"])[:3]
                assert page.locator("#raw").inner_text()==" → ".join("F"+str(p) for p in expected)
                # Mutate every control category before checking the exact restored defaults.
                page.locator("#start").select_option(str(len(s["events"])-1))
                page.locator("#file").select_option(str(1 if s["file"]!=1 else 2))
                last=len(s["events"])
                pin=page.get_by_role("checkbox",name=f"Pin search {last}",exact=True)
                if pin.is_checked():
                    pin.uncheck()
                page.get_by_role("checkbox",name=f"Keep search {last}",exact=True).click()
                page.locator("#reset").click()
                assert int(page.locator("#start").input_value())==0
                assert all(page.locator(f'[aria-label="Keep search {j+1}"]').is_checked()==bool(s["mask"]>>j&1) for j in range(len(s["events"])))
                assert int(page.locator("#file").input_value())==s["file"]
                assert all(page.locator(f'[aria-label="Pin search {j+1}"]').is_checked()==bool(s["fixed"]>>j&1) for j in range(len(s["events"])))
                totals.update(page.evaluate(DRIVER,[t for t in cases if t["scene"]==i]))
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.locator("#scene").select_option("0" if label=="desktop" else "1")
            if label=="desktop":
                page.get_by_role("button",name="Position 2, unavailable").click()
            shot=HERE/("preview-"+label+".png")
            new=Path(tmp)/shot.name if verify else shot
            page.screenshot(path=new,full_page=True,animations="disabled")
            if verify:
                verify_pixels(shot,new)
            assert not errors and req==[HTML.as_uri()]
            out[label]=dict(**totals,width=width,height=height,full_document=Image.open(new).size,
                png_sha256=hashlib.sha256(shot.read_bytes()).hexdigest(),local_documents=1,
                external_requests=0,uncaught_errors=0,horizontal_overflow=False)
            ctx.close()
        browser.close()
    out["html_sha256"]=hashlib.sha256(HTML.read_bytes()).hexdigest()
    report=HERE/"verification.json"
    if verify:
        assert json.loads(report.read_bytes())==json.loads(json.dumps(out))
    else:
        report.write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
    print(out)


if __name__=="__main__":
    main()
