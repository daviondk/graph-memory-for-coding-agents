"""Check manuscript evidence, original ranks, the reduction audit and four-page PDF."""
import argparse
import hashlib
import json
import re
from fractions import Fraction
from pathlib import Path
import pymupdf
from PIL import Image,ImageChops
from figure import CROP
import proof_audit

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
FILES=("groups/results.json","groups/cover.json","groups/cover.py","groups/group_rank.py","external/results.json",
       "external_groups/results.json","external_groups/audit.json","external_groups/source.json",
       "external_content/results.json","groups_external/results.json","groups_external/exhaustive.json","storage/results.json","storage/control-results.json","demo/verification.json","demo/preview.png","demo/grouped-replay.html",
       "manuscript/proof-audit.json","manuscript/proof_audit.py","manuscript/witness.png")
def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(name):
    return json.loads((ROUND/name).read_bytes())


def ranking(events,mask):
    scores={}; recent={}
    for i,(den,files) in enumerate(events):
        if not (mask>>i)&1: continue
        for pos,p in enumerate(files):
            scores[p]=scores.get(p,0)+Fraction(1,den)
            recent[p]=(i,-pos)
    return sorted(scores,key=lambda p:(scores[p],recent[p]),reverse=True)


def numerics(tex):
    gg=read("groups/results.json")
    scenes={}
    for key,ex in gg["examples"].items():
        assert len(ex["events"])==3 and ex["blocks"]==[3,4] and ex["required"]==2
        ranks={}
        for mask in (4,5,6,7):
            order=ranking(ex["events"],mask)
            ranks[mask]=order.index(ex["file"])+1 if ex["file"] in order else None
        grouped=[x for i,x in ranks.items() if i in (4,7) and x]
        indiv=[x for x in ranks.values() if x]
        assert [min(grouped),max(grouped),None in (ranks[4],ranks[7])]==ex["grouped"][:3]
        assert [min(indiv),max(indiv)]==[ex["independent"][k] for k in ("low","high")]
        scenes[key]={str(k):v for k,v in ranks.items()}
    f4=gg["examples"]["lite/new guarantee"]
    assert f4["file"]==4 and f4["stamps"]==[95,98,104]
    assert list(scenes["lite/new guarantee"].values())==[1,1,8,2]
    assert ranking(f4["events"],6)[:3]==[9,10,11] and ranking(f4["events"],7)[:2]==[2,4]
    def row(name,p):
        cells=[p["windows"],p["possible"]+p["lost_possible"],p["possible"],p["guaranteed"]-p["new_guarantees"],p["guaranteed"]]
        assert (name+" & "+" & ".join(map(str,cells))+r"\\") in tex
        return cells
    panels={}
    for name,key in (("SWE-ContextBench","lite"),("SWE-agent","swe_agent")):
        v=gg["panels"][key]["between_reads"];panels[key]=row(name,v)
        assert [v["informative_windows"],v["windows_set_changed"],v["windows_set_changed_units"],v["unique_orders"],v["group_worlds"]]==(
            [43,14,9,501,639] if key=="lite" else [2,1,1,126,130])
    assert [gg["panels"]["lite"]["singleton"][k] for k in ("possible","guaranteed")]==[920,457]
    assert [gg["panels"]["lite"]["reversed_sizes"][k] for k in ("lost_possible","new_guarantees")]==[8,2]
    assert gg["random"]["windows"]==400
    group_ext=read("external_groups/results.json")
    ext=read("external/results.json")
    for run,nloss in (("0",3),("1",4)):
        v=group_ext[run+"/burst"]["counts"]
        panels["rebench/"+run]=row("SWE-rebench run "+run,v)
        assert v["informative_windows"]==0 and v["included_trajectories"]==110
        assert ext[run]["H16"]["counts"]["loss_files"]==nloss
    replications=read("groups_external/results.json")
    enumeration=read("groups_external/exhaustive.json")
    for run,n in (("3",(435,2012,1867,770,776,128,70,31,705)),("4",(451,2123,1993,781,790,136,69,32,761))):
        c=replications[run]["counts"]
        counts=[c[k] for k in ("windows","ind_possible","group_possible","ind_guaranteed","group_guaranteed","informative_windows","windows_membership_changed")]
        assert counts+[replications[run]["tasks"]["membership_changed"],enumeration[run]["interior_change_equal_endpoints"]]==list(n)
        assert " & ".join(["SWE-rebench run "+run,*map(str,n[:5])])+r"\\" in tex
        panels["rebench/"+run]=list(n[:5])
    assert read("external_groups/audit.json")==dict(group_masks=849,independent_masks=849,windows=325)
    expanded=read("external_content/results.json")["expanded/H16"]["counts"]
    assert [expanded[k] for k in ("windows","initial","safe_one","safe_all","loss_files","loss_tasks","loss_projects")]==[487,1408,763,660,103,33,25]
    assert "763 of 1,408" in tex and "660 survived" in tex
    storage=read("storage/results.json")
    timing=read("storage/control-results.json")["stats"]
    for plan,label in (("raw_replay","Source"),("shared","Shared groups"),("window","Per window")):
        size=storage["rows"]["raw" if plan=="raw_replay" else plan]["bytes"]
        values=[format(timing[mode][panel][plan]["bounds"]["p95_ns"]/1000,".1f")
                for mode in ("pinned","autocommit") for panel in ("lite","swe_agent")]
        assert " & ".join([label,format(size,","),*values])+r"\\" in tex
    assert storage["audit"]["real"]["file_bounds"]==3325 and storage["audit"]["real"]["reference_orders"]==769
    cov=read("groups/cover.json")
    assert [sum(v[k] for v in cov.values()) for k in ("legal_masks","instances")]==[28900,150]
    independent=proof_audit.main()
    assert independent==read("manuscript/proof-audit.json")
    assert "D=2n-2" in tex and "D s_{b_e}=s+c_e" in tex and "NP-complete" in tex
    browser=read("demo/verification.json")
    assert (browser["html_sha256"],browser["file_pin_policy_checks"],browser["network"],browser["javascript_errors"])==(sha((ROUND/"demo/grouped-replay.html").read_bytes()),520,0,0)
    return dict(panels=panels,scene_ranks_by_source_mask=scenes,independent_reduction_subsets=sum(v["subsets"] for v in independent.values()))


def check(render):
    tex=(HERE/"paper.tex").read_text(encoding="utf-8")
    measured=numerics(tex)
    assert not any(l.rstrip()!=l for l in tex.splitlines())
    with Image.open(ROUND/"demo/preview.png") as screen, Image.open(HERE/"witness.png") as figure:
        assert ImageChops.difference(screen.convert("RGB").crop(CROP),figure).getbbox() is None
    doc=pymupdf.open(HERE/"paper.pdf")
    assert len(doc)==4 and doc.metadata["author"]=="Working draft, authorship pending"
    want=set(re.findall(r"\\href\{(https://[^}]+)",tex));got=set()
    assert any("8071936cfcf14b1d7db1f2fd6fdcae6568de01f4" in url for url in want)
    pages=[];preview=HERE/".preview"
    if render: preview.mkdir(exist_ok=True)
    for i,page in enumerate(doc,1):
        words=page.get_text("words")
        assert list(page.rect)==[0,0,612,792] and len(words)>280
        assert all(w[0]>42 and w[2]<570 and w[1]>30 and w[3]<735 for w in words)
        assert len(page.get_images())==int(i==2)
        got.update(link["uri"] for link in page.get_links() if link.get("uri"))
        raster=page.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False)
        if render:raster.save(preview/f"page-{i}.png")
        pages.append(dict(words=len(words),raster_sha256=sha(raster.samples)))
    assert got==want
    return dict(input_sha256={f:sha((ROUND/f).read_bytes()) for f in FILES},paper_sha256=sha((HERE/"paper.pdf").read_bytes()),
                tex_sha256=sha(tex.encode()),verified=measured,pages=pages,dimensions_pt=[612,792],links=sorted(got))


def check_links(urls):
    import requests
    for url in urls:
        if "/graph-memory-for-coding-agents/blob/" in url:
            raw=url.replace("https://github.com/","https://raw.githubusercontent.com/").replace("/blob/","/")
            response=requests.get(raw,timeout=25);response.raise_for_status()
            assert response.content==(ROUND/"demo/grouped-replay.html").read_bytes()
        else:
            with requests.get(url,timeout=25,stream=True) as response: response.raise_for_status()


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--render",action="store_true")
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--links",action="store_true");opt=cli.parse_args()
    out=check(opt.render)
    target=HERE/"verification.json"
    if opt.verify: assert json.loads(target.read_bytes())==out
    else: target.write_text(json.dumps(out,sort_keys=True,indent=2)+"\n",encoding="utf8")
    if opt.links:check_links(out["links"])
    print(out["paper_sha256"],[p["words"] for p in out["pages"]])
