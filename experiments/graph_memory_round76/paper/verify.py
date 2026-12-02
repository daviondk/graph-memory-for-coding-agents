"""Audit R75 preserved results, new R76 cost claims, the pinned case and the four-page PDF."""
from collections import Counter
import gzip
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import subprocess
import sys
import pymupdf

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round75/paper"
SCALE = HERE.parent / "scale"


def module(directory, filename, alias):
    sys.path.insert(0,str(directory))
    spec = spec_from_file_location(alias,directory / filename)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def validate(render):
    tex = (HERE / "paper.tex").read_text("utf-8")
    original = module(OLD, "verify.py", "previous_paper")
    original_checks = original.evidence(tex)
    demo = module(SCALE / "demo", "check.py", "demo_check")
    original_rank, feasible = demo.oracle(demo.case())
    target = demo.case()["target"]
    assert original_rank.index(target) == 14 and len(feasible) == 8
    frontier = [v for v in feasible if not any(w[0]<=v[0] and w[1]<=v[1] and w[:2]!=v[:2] for w in feasible)]
    assert sorted(frontier) == [(4,59,102), (5,42,121)]
    assert demo.solve(feasible,17,1) == (4,59,102) and demo.solve(feasible,16,1) == (5,42,121)
    counts, tasks = Counter(), set()
    rows = json.loads(gzip.decompress((SCALE / "queries.json.gz").read_bytes()))
    for w in rows:
        for p,sm,cm,se,ce,sc,cc,s_events,c_events,*_ in w["rows"]:
            counts["queries"] += 1
            if sm in (0,None):
                continue
            counts.update(reachable=1, strict=int(cc<sc), group_first_cost=sc, min_cost=cc,
                          event_price_strict=int(c_events<s_events))
            if cc < sc:
                tasks.add(w["task"])
    assert [counts[k] for k in ("queries","reachable","strict","group_first_cost","min_cost","event_price_strict")] == [
        30071,3434,62,30830,30472,1]
    assert len(tasks)==17 and round(100*(1-30472/30830),2)==1.16
    assert all(v in tex for v in ("30,830","30,472","1.16","1.81","17 tasks","$a<17b$",
                                  "four groups contain 59","five groups contain 42","all 128 subsets"))
    assert "98e25f9dabdbf9b00f514f6f5cf3f7ef18effc18" in tex
    assert "75a52e0c4756346fd2ee2ad38d4e4e934aac7ba1" in tex and "2588555.2588578" in tex
    if render:
        out=HERE/".preview"
        out.mkdir(exist_ok=True)
        subprocess.run(["pdftoppm","-r","110","-png",str(HERE/"paper.pdf"),str(out/"page")],check=True)
    links=set()
    pages=[]
    with pymupdf.open(HERE/"paper.pdf") as doc:
        assert len(doc)==4 and doc.metadata["author"]=="Working draft, authorship pending"
        for i,page in enumerate(doc,1):
            words=page.get_text("words")
            assert 330<len(words)<1200 and list(page.rect)==[0,0,612,792]
            assert all(45<w[0] and w[2]<567 and 30<w[1] and w[3]<733 for w in words)
            assert len(page.get_images())==int(i in {2,3})
            links.update(x["uri"] for x in page.get_links() if x.get("uri"))
            raster=page.get_pixmap(alpha=False)
            pages.append(dict(words=len(words),lowest=round(max(w[3] for w in words),1),
                              raster_sha256=sha256(raster.samples).hexdigest()))
        text = " ".join(page.get_text() for page in doc)
        assert all(t in text for t in ("30,830","30,472","1.16%","1.81%","81,055","F09","Codex","GQBE"))
    assert links==set(re.findall(r"\\href\{(https://[^}]+)\}",tex))
    if (HERE/"paper.log").is_file():
        log=(HERE/"paper.log").read_text(encoding="utf-8",errors="replace")
        assert "Overfull" not in log and "undefined references" not in log and "Citation" not in log
    return dict(inherited_claims=original_checks,weighted_claims=dict(counts),changed_tasks=len(tasks),
                case_frontier=sorted(frontier),links=sorted(links),pages=pages,pdf_sha256=digest(HERE/"paper.pdf"),
                tex_sha256=digest(HERE/"paper.tex"),guided_sha256=digest(OLD/"guided.png"),cost_sha256=digest(HERE/"cost.png"))


if __name__=="__main__":
    result=validate("--render" in sys.argv)
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"verification.json"
    if "--verify" in sys.argv:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print(result["pages"])
