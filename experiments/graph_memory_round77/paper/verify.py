"""Verify the publication against archived case-level results, exact pins and the rendered PDF."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import pymupdf

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
OLD=ROUND.parent/"graph_memory_round76"
SPARSE=ROUND/"point/sparse"
PINS=ROUND/"pins"
EXTERNAL=ROUND/"external_solver"


def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def validate(render):
    manuscript=(HERE/"paper.tex").read_text("utf-8")
    # Rebuild independent gold answers and reaggregate the archived raw observations.
    for script in (OLD/"paper/verify.py",ROUND/"point/study.py",SPARSE/"benchmark.py",PINS/"study.py",EXTERNAL/"study.py"):
        subprocess.run([sys.executable,"-B",str(script),"--verify"],check=True,stdout=subprocess.DEVNULL)
    sparse=read(SPARSE/"results.json")["by_family"]
    urls=set(re.findall(r"\\href\{(https://[^}]+)\}",manuscript))
    assert any("96410a0596e2aa7d7eafe3c7f5fe28d616e477c2" in u for u in urls)
    assert any("04a320022cd8ef067ab6b8a6570818b5c162e7a1" in u for u in urls)
    assert any("2d997587cb92ef253f6c3ba708192a317a3fd56a" in u for u in urls)
    control=read(EXTERNAL/"summary.json")
    assert control["n"]==224 and control["repeats"]==6 and control["audits"]["unsat"]==189
    for fam in ("Claude","moatless"):
        observed=control["panels"][fam]["all"]["time"]
        for key in ("S","Z","Z_candidate"):
            assert f"{observed[key]['p95_us']/1000:.3f}" in manuscript
    vals={}
    for family,label in (("Claude","Claude Code"),("moatless","Moatless"),("codestory","CodeStory")):
        row=sparse[family]; summary=row["all"]["query"]
        match=re.search(re.escape(label)+" "+re.escape(f"($n={row['queries']}$)")+
            r" & ([\d.]+) & ([\d.]+) & ([\d.]+) & ([\d.]+)",manuscript)
        assert match and all(abs(float(v)-summary[k])<.005001 for v,k in
                             zip(match.groups(),("L_p50","S_p50","L_p95","S_p95")))
        assert summary["lower"]==row["queries"] and row["leave_one_task_out"]["faster"]==row["tasks"]
        vals[family]=summary
    assert sum(row["worlds"] for row in sparse.values())==56911
    cls=read(ROUND/"point/results.json")["Claude"]
    assert cls["exhaustive"]["extra"]==1 and round(cls["all"]["algorithms"]["C"]["p95_us"],2)==177.41
    pins=read(PINS/"summary.json")["panels"]
    c=pins["claude"]
    assert [c[k] for k in ("single_free","single_surcharge","single_impossible","individually_free_pairs",
           "joint_impossible","joint_surcharge","joint_free","all_pin_queries")]==[443,1452,6186,150,113,19,18,83154]
    assert not any(v.get("individually_free_pairs",0) for k,v in pins.items() if k!="claude")
    ex=read(PINS/"example.json")
    answers=dict(zip(ex["pins"],ex["answers"]))
    for pinned,cost in ((0,19),(8,19),(32,19),(64,25)):
        m=answers[pinned]; assert not m&pinned
        assert sum(v for i,v in enumerate(ex["weights"]) if m&(1<<i))==cost
    assert answers[40] is None
    checked=read(ROUND/"exhibit/verification.json")
    links=set(); pages=[]; body=[]
    if render:
        dest=HERE/".preview"
        dest.mkdir(exist_ok=True)
        subprocess.run(["pdftoppm","-r","110","-png",str(HERE/"paper.pdf"),str(dest/"page")],check=True)
    with pymupdf.open(HERE/"paper.pdf") as doc:
        assert len(doc)==4 and doc.metadata["author"]=="Working draft, authorship pending"
        for i,p in enumerate(doc,1):
            words=p.get_text("words")
            assert 330<len(words)<1200 and list(p.rect)==[0,0,612,792]
            assert all(45<w[0] and w[2]<567 and 30<w[1] and w[3]<733 for w in words)
            assert len(p.get_images())==int(i in {2,3})
            body.append(p.get_text())
            links.update(link["uri"] for link in p.get_links() if link.get("uri"))
            pages.append(dict(words=len(words),lowest=round(max(w[3] for w in words),1),
                              rendered_sha256=sha256(p.get_pixmap(alpha=False).samples).hexdigest()))
    rendered=" ".join(body)
    assert links==urls
    assert all(v in rendered for v in ("1,132","119.99","93.94","48.61","56,911","83,154","30,830","30,472","1.16%",
                                       "443","1,452","6,186","113 pairs","G6","25 mentions","Codex","GQBE","Roy"))
    log=HERE/"paper.log"
    if log.is_file():
        buf=log.read_text(encoding="utf-8",errors="replace")
        assert "Overfull" not in buf and "undefined references" not in buf and "Citation" not in buf
    return dict(pages=pages,links=sorted(links),sparse_latency=vals,weighted_solver_sha=sha(EXTERNAL/"summary.json"),
                pins_summary_sha=sha(PINS/"summary.json"),server_verification_sha=sha(ROUND/"exhibit/verification.json"),
                guided_sha=sha(ROUND.parent/"graph_memory_round75/paper/guided.png"),pins_figure_sha=sha(HERE/"pins.png"),
                pdf_sha=sha(HERE/"paper.pdf"),tex_sha=sha(HERE/"paper.tex"))


if __name__=="__main__":
    result=validate("--render" in sys.argv)
    raw=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"verification.json"
    if "--verify" in sys.argv:
        assert raw==file.read_bytes()
    else:
        file.write_bytes(raw)
    print(result["pages"])
