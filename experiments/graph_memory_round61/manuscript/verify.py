"""Check both printed tables, examples, textual claims, local link targets and PDF layout."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

import fitz

HERE=Path(__file__).resolve().parent
R61=HERE.parent
PANELS=("r60","r59","replication","seed_pair")
DEPTHS=(8,12,16,32)


def load(path):
    return json.loads(path.read_bytes())


def check():
    cache=load(R61/"frontier_cache/results.json")
    cache.update(load(R61/"frontier_cache/transfer-results.json"))
    buffer=load(R61/"frontier_buffer/results.json")
    net=load(R61/"frontier/results.json")["total"]
    static=load(R61/"frontier_observed/results.json")["summary"]
    proof=load(R61/"frontier_proof/proof.json")["exhaustive"]
    timing=load(R61/"latency/results.json")
    examples=load(R61/"frontier_cache/examples.json")
    paper=(HERE/"paper.tex").read_text(encoding="utf-8")
    main=[]
    for mode in ("full_map","known","scalar","per_partner","lexicographic"):
        row=cache[f"r60/1024/{mode}"]["totals"]
        main.append([row[k] for k in ("wire","calls","sql_bytes")])
    assert main==[[9147,171,26089],[8612,291,68993],[7940,267,60455],[7447,250,53426],[6939,234,48618]]
    first=net["frontier"]
    assert [first[k] for k in ("wire","queries","posting_bytes","body_bytes","body_rows","tie_expanded")]==[14314,485,21912,107223,15939,308]
    assert net["versus"]["old_server"]["wire"]==22511
    last=buffer["r60/1024/lexicographic/16"]["total"]
    assert [last[k] for k in ("wire","calls","sql_bytes")]==[6191,167,26093]
    sweep=[[buffer[f"{g}/1024/lexicographic/{h}"]["total"]["wire"] for h in DEPTHS] for g in PANELS]
    assert sweep==[[6939,6284,6191,8170],[11111,10471,11312,15446],[11539,11274,12630,18406],[30731,33801,36849,46596]]
    sums={g:cache[f"{g}/0/stateless"]["totals"]["queries"] for g in PANELS}
    assert list(sums.values())==[485,721,783,1280]
    for g,depth16,full in (("r60",5491,6224),("r59",8623,10651)):
        assert cache[f"{g}/4096/full_map"]["totals"]["wire"]==full
        assert buffer[f"{g}/4096/lexicographic/16"]["total"]["wire"]==depth16
    pairs=[(g,c,h) for g in PANELS for c in (1024,4096) for h in DEPTHS]
    assert [sum(buffer[f"{g}/{c}/lexicographic/{h}"]["total"]["wire"] < buffer[f"{g}/{c}/{m}/{h}"]["total"]["wire"] for g,c,h in pairs) for m in ("known","scalar")]==[32,29]
    for mode,val in (("stateless",(917,33)),("memo_frontier",(360,15)),("per_partner",(360,15))):
        cap=0 if mode=="stateless" else 1024
        row=static[f"False/{cap}/{mode}"]
        assert (row["wire"],row["calls"])==val and row["sessions"]==8 and row["checks"]==33
    assert [proof[k] for k in ("gold_rankings_computed","equality_cases","false_naive_greater_equal","tie_aware_extra_rank_checks")]==[3145728,845568,207168,380640]
    assert [round(median(timing[f"{b}/2/{name}"]["online_ns"]/1e6 for b in range(3)),1) for name in ("full","lex8","lex16")]==[619.5,737.7,579.3]
    assert [(e["append_prefix"], e["commit"][:10], e["request_bytes"]+e["reply_bytes"]) for e in examples]==[(136,"a766d3a2a2",0),(142,"7ed7d3a0c9",0),(141,"e07f6a11d5",30)]
    for row in main:
        assert all(f"{x:,}" in paper for x in row)
    for row in sweep:
        assert all(f"{x:,}" in paper for x in row)
    with fitz.open(HERE/"paper.pdf") as doc:
        assert len(doc)==4 and doc.metadata["author"]=="Anonymous authors"
        assert all(tuple(p.rect)==(0,0,612,792) for p in doc)
        links={a.get("uri") or a.get("file") for p in doc for a in p.get_links()}
        external=sorted(v for v in links if v and v.startswith("https://"))
        relative=sorted(v for v in links if v and v.startswith("../"))
        assert len(external)==6 and len(relative)==3 and all((HERE/k).is_file() for k in relative)
        fonts={r[0] for p in doc for r in p.get_fonts()}
        assert all(doc.extract_font(i)[3] for i in fonts)
        sheets=[]
        for p in doc:
            blocks=p.get_text("blocks")
            assert all(x[0]>=45 and x[2]<=567 and x[1]>=45 and x[3]<735 for x in blocks)
            sheets.append(dict(words=len(p.get_text().split()),blocks=len(blocks)))
        complete=" ".join(p.get_text() for p in doc)
        assert all(f"{v:,}" in complete for row in [*main,*sweep] for v in row)
    artifacts={p.name:sha256(p.read_bytes()).hexdigest() for p in (HERE/"paper.tex",HERE/"paper.pdf",HERE/"viewer.png",HERE/"architecture.pdf",HERE/"refill-work.pdf")}
    return dict(pages=sheets,dimensions_pt=[612,792],embedded_fonts=len(fonts),links=external,
                package_links=relative,main=main,transfer_bytes=sweep,queries=sums,artifacts=artifacts)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true")
    args=ap.parse_args()
    result=check()
    if args.verify:
        assert result==load(HERE/"verification.json")
    else:
        (HERE/"verification.json").write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print("Verified four pages, tables, six source links and three artifact links.")
