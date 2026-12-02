"""Cross-check paper claims against frozen per-task measurements and render with cached TeX."""
import argparse
from fractions import Fraction
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import fitz
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
CROP = (49, 527, 1082, 851)


def read(name):
    p = ROUND/name
    b = p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix == ".gz" else b)


def check(test, why):
    if not test:
        raise ValueError(why)


def paired(values, groups, seed):
    which = sorted(set(groups))
    ids = np.array([which.index(g) for g in groups])
    draws = np.random.default_rng(seed).integers(len(which), size=(10000,len(which)))
    d = np.array(values)
    reps = np.bincount(ids, weights=d)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
    return [d.mean(), *np.quantile(reps,[.025,.975])]


def add(records,field):
    return sum(r.get(field,0) for r in records)


def claims():
    placements = read("placement/task_metrics.json.gz")
    controls = read("controls/task_metrics.json.gz")
    transfer = read("transfer/task_metrics.json.gz")
    expected = {
        "PlusBare": (581,29184,46200,55704), "UniformBare": (581,31050,48066,57856),
        "QueryMemo": (409,22323,34355,39962), "PlusBoth": (90,8181,11293,18369),
        "UniformBoth": (90,8521,11633,18788), "RawPool": (295,31134,41302,60897),
        "QueryMaintain": (386,21409,32753,37831), "InternPool": (28,1261,1885,8315)}
    for run,n in (("0",1139),("1",1185)):
        keys = sorted(k for k,r in placements.items() if r["panel"]=="Spring"+run and r["new_project"])
        rows = [placements[k] for k in keys]
        active = [k for k in keys if placements[k]["queries"]]
        groups = [placements[k]["project"] for k in active]
        check((add(rows,"queries"),len(active),len(set(groups))) ==
              ((1139,96,73) if run=="0" else (1185,98,74)), "denominators "+run)
        for arm,wanted in expected.items():
            rec = [placements[k]["arms"].get(arm) or controls[k][arm] for k in keys]
            check(all(r.get("exchange",0)==16*r.get("sql",0)+8*r.get("rows",0)+r.get("blob",0) for r in rec),
                  "per-task wire formula "+arm)
            totals = tuple(add(rec,z) for z in ("sql","blob","exchange"))
            check(totals==wanted[:3] if run=="0" else totals[-1]==wanted[-1], "placement "+arm+" "+run)
        if run=="0":
            gain = [(placements[k]["arms"]["QueryMemo"]["exchange"]-placements[k]["arms"]["PlusBoth"]["exchange"])
                    /placements[k]["queries"] for k in active]
            check(np.allclose(paired(gain,groups,850702),[21.45,17.20,26.32],atol=.005), "primary placement")
            check(sum(x>0 for x in gain)==80 and sum(x==0 for x in gain)==16, "direction")
            gap = [(placements[k]["arms"]["PlusBoth"]["exchange"]-controls[k]["InternPool"]["exchange"])
                   /placements[k]["queries"] for k in active]
            check(np.allclose(paired(gap,groups,850702),[5.65,1.84,10.29],atol=.005), "intern control")
            records = [controls[k]["InternPool"] for k in keys]
            check((add(records,"all_resident_reads"),add(records,"image_bytes_written"))==(1111,514977),"paid intern")
            for arm in ("UniformBoth","PlusBoth"):
                rec = [placements[k]["arms"][arm] for k in keys]
                check((add(rec,"rows"),add(rec,"duplicates"))==(209,99),"remote duplicates")
        tk = sorted(k for k,r in transfer.items() if str(r["run"])==run and r["new"] and r["demand"].get("reads"))
        check(len(tk)==len(active), "transfer task counts")
        articles = [transfer[k]["demand"] for k in tk]
        check(add(articles,"reads")==n, "transfer reads")
        if run=="0":
            check([add(articles,z) for z in ("answer_rows","old_only","multiple")]==[2526,464,552], "prefix answers")
            delta = [(transfer[k]["metrics"]["UniformParts"]["modeled_bytes"]-
                      transfer[k]["metrics"]["PlusByte"]["modeled_bytes"])/transfer[k]["demand"]["reads"] for k in tk]
            check(np.allclose(paired(delta,[transfer[k]["project"] for k in tk],850315),[1.46,1.18,1.74],atol=.005),
                  "independent transfer")
    july = read("controls/results.json")["Cursor3/all"]
    check(july["totals"]["InternPool"]["exchange"]==19766 and
          read("placement/results.json")["Cursor3/all"]["totals"]["PlusBoth"]["exchange"]==14825, "July control")
    check(july["contrasts"]["InternPool"]["ci"][0]<0<july["contrasts"]["InternPool"]["ci"][1], "July interval")
    mixed = read("hybrid/task_metrics.json.gz")
    better_projects = {}
    for run,expected_rows in {
        "2":(1112,96,72,2549,{"HybridLRU":(4,332,460),"InternPool":(34,2113,3017),"PlusBoth":(118,13104,17520)}),
        "3":(1108,98,74,2315,{"HybridLRU":(12,1044,1428),"InternPool":(89,10374,14062),"PlusBoth":(68,7036,9396)})
    }.items():
        rows = [r for k,r in sorted(mixed.items()) if r["panel"]=="Spring"+run and r["new"]]
        active = [r for r in rows if r["reads"]]
        projects = [r["project"] for r in active]
        check((add(rows,"reads"),len(active),len(set(projects)),add(rows,"answers"))==expected_rows[:4],"hybrid denominators")
        for arm,v in expected_rows[4].items():
            records = [r["methods"][arm] for r in rows]
            check(tuple(add(records,z) for z in ("sql","blob","exchange"))==v, "hybrid "+arm)
            check(all(r.get("exchange",0)==16*r.get("sql",0)+8*r.get("rows",0)+r.get("blob",0) for r in records),
                  "hybrid wire bytes")
        better_projects[run] = {r["project"] for r in active if r["methods"]["InternPool"].get("exchange",0) >
                                r["methods"]["HybridLRU"].get("exchange",0)}
        check(all(r["methods"]["HybridLRU"].get("exchange",0)<=r["methods"]["InternPool"].get("exchange",0)
                  for r in active),"source of project gain")
        if run=="2":
            check(all(sum(r["methods"][arm].get("all_resident_reads",0) for r in rows)==1078
                      for arm in ("InternPool","HybridLRU")), "all-resident demand")
            for arm,want in (("InternPool",[1.814,.407,3.617]),("PlusBoth",[9.620,4.157,16.653])):
                gain = [(r["methods"][arm].get("exchange",0)-r["methods"]["HybridLRU"].get("exchange",0))/r["reads"]
                        for r in active]
                check(np.allclose(paired(gain,projects,850703),want,atol=.00051), "hybrid cluster interval")
                if arm=="InternPool":
                    check((sum(g>0 for g in gain),sum(g==0 for g in gain))==(6,90), "hybrid task directions")
    check(len(better_projects["2"])==len(better_projects["3"])==6 and
          better_projects["2"].isdisjoint(better_projects["3"]),"project replication coverage")
    theory = read("../graph_memory_round84/theory/results.json")["production"]["Adaptive"]["exact"]
    check([round(100*float(Fraction(theory[k])),6) for k in ("lower_one_byte","coverage")]==[1.953125,2.045158], "bound")
    agent = read("agent/results.json")
    check(agent["oracle"]==3 and set(agent["passed"].values())=={3} and
          all(v["all"]["n"]==12 and v["all"]["ties"]==12 for v in agent["comparisons"].values()), "repair endpoints")
    latency = read("latency/results.json")["Cursor3"]["time"]
    for field,want,tol in (("query_us_per_read",[36.14,16.95,5.48],.005),("stream_ms_per_session",[1.035,.757,.266],.00051)):
        check(np.allclose([latency[field]["absolute"][m] for m in ("PlusByte","UniformParts","Fused")],want,atol=tol),
              "base timing "+field)
    v=latency["query_us_per_read"]["contrast"]["PlusByte-UniformParts"]
    check(np.allclose([v["mean"],*v["ci95"]],[18.98,15.48,22.28],atol=.005),"base time contrast")
    htime=read("hybrid_time/results.json")
    for key,expect in (("Spring2",[212.07,206.71,90.82]),("Spring3",[210.62,207.21,87.35])):
        modes=htime[key]["modes"]
        check(np.allclose([modes["session"]["methods"][m]["mean_us"] for m in ("HybridLRU","InternPool","PlusBoth")],
                          expect,atol=.005),"all-placement session wall time")
    t=htime["Spring2"]["modes"]
    for m,want in (("InternPool",[5.36,-2.41,14.16]),("PlusBoth",[121.25,97.24,148.20])):
        v=t["session"]["hybrid_minus"][m]
        check(np.allclose([v["delta_us"],*v["ci95"]],want,atol=.005),m+" hyb time contrast")
    check(np.allclose([t["read"]["hybrid_minus"][m]["delta_us"] for m in ("InternPool","PlusBoth")],
                      [-19.57,83.74],atol=.005),"read wall time")
    rpc=read("rpc/results.json")
    for run,wait,against,want in (("Spring2","0","PlusBoth",[133.17,106.44,160.71]),
            ("Spring3","0","PlusBoth",[138.71,109.45,170.30]),("Spring2","4","InternPool",[-85.36,-182.38,-8.46]),
            ("Spring2","4","PlusBoth",[-158.00,-338.39,-8.04]),("Spring3","4","InternPool",[-173.82,-347.49,-35.83]),
            ("Spring3","4","PlusBoth",[-61.46,-227.48,68.70])):
        value=rpc[run]["delays"][wait]["hybrid_minus"][against]
        check(np.allclose([value["delta_us"],*value["ci95"]],want,atol=.005),"loopback latency "+run+wait+against)
    for m,want in (("HybridLRU",36646),("InternPool",39501),("PlusBoth",55508)):
        fields=rpc["Spring2"]["wire"][m]
        check(fields["bytes"]==want==sum(x[1]+x[2] for x in fields["frames"].values()),"application frames")
    sys.path.insert(0,str(ROUND/"exhibit"))
    from engine import world
    earlier=world(8,"PlusBoth","memo")
    check(earlier["file"]=="F4" and earlier["answer"][0]["source"]==0 and
          len(earlier["answer"][0]["files"])==6,"earlier source at step 8")
    for case,step,name,ids,wire in (
            ("memo",40,"QueryMemo",[0,2],(1,8,8,32)),("memo",40,"PlusBoth",[0,2],(0,0,0,0)),
            ("sketch",47,"InternPool",[0,1,5,6],(1,99,32,147)),("sketch",47,"PlusBoth",[0,1,5,6],(0,0,0,0)),
            ("dictionary",70,"PlusBoth",[2,4,5],(1,168,24,208)),("dictionary",70,"InternPool",[2,4,5],(0,0,0,0)),
            ("sketch",47,"HybridLRU",[0,1,5,6],(0,0,0,0)),("dictionary",70,"HybridLRU",[2,4,5],(0,0,0,0))):
        r=world(step,name,case)
        check([z["source"] for z in r["answer"]]==ids,"actual source keys")
        check(tuple(r["selected"][k] for k in ("selects","blob","keys","exchange"))==wire,"rendered SQL receipt")
        if step==47 and name=="HybridLRU":
            before=r["selected"]["before"]
            check(before["bytes"]==269 and r["cap"]==273 and before["dictionary_entries"]==31,"mixed state")
        if step==70 and name in ("InternPool","HybridLRU"):
            b=r["selected"]["before"]
            check((b["bytes"],r["cap"],b["dictionary_entries"],len(b["sources"]))==(285,287,35,11),"dictionary view")


def pdf_checks(pdf):
    with fitz.open(pdf) as doc:
        check(2<=len(doc)<=4,"2 to 4 pages")
        for p in doc:
            check(tuple(p.rect)==(0,0,612,792),"US letter")
            check(len(p.get_text().split())>=80,"sparse page")
            check(all(p.rect.contains(fitz.Rect(w[:4])) for w in p.get_text("words")),"off-page typography")
            check(all(doc.extract_font(f[0])[3] for f in p.get_fonts()),"embedded fonts")
        whole=unicodedata.normalize("NFKC"," ".join(p.get_text() for p in doc))
        for value in ("11,293","34,355","8,181","22,323","11,633","18,369","39,962","21.45","17.20","26.32",
                      "1,885","8,315","19,766","3,017","17,520","14,062","1.814","0.407","3.617",
                      "36,646","55,508","158.00","61.46","18.98","15.48","22.28","212.07","90.82","121.25","148.20","OpenAI Codex","REFERENCES"):
            check(value in whole,"missing printed value "+value)
        check("??" not in whole and "\ufffd" not in whole,"unresolved glyph or reference")
        links=[ln.get("uri","") for p in doc for ln in p.get_links()]
        for q in ("P330.PDF","parquet.apache","graph_memory_round84/theory","graph_memory_round85",
                  "ed7fa382d5a6bbdd","cdae27cdd16673f0"):
            check(any(q in link for link in links),"reference link "+q)
        check(any(im[2:4]==(CROP[2]-CROP[0],CROP[3]-CROP[1]) for p in doc for im in p.get_images()),"browser capture")
        print("Verified claims and",len(doc),"rendered PDF pages.")


def build():
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        work=Path(name)
        shutil.copyfile(HERE/"paper.tex",work/"paper.tex")
        with Image.open(ROUND/"exhibit/snapshot.webp") as src:
            src.crop(CROP).save(work/"view.png")
        subprocess.run(["tectonic","--only-cached","paper.tex"],cwd=work,check=True,
                       env=dict(os.environ,SOURCE_DATE_EPOCH="1"))
        pdf_checks(work/"paper.pdf")
        shutil.copyfile(work/"paper.pdf",HERE/"paper.pdf")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    choose=cli.add_mutually_exclusive_group(required=True)
    choose.add_argument("--build",action="store_true")
    choose.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    claims()
    if args.build:
        build()
    else:
        pdf_checks(HERE/"paper.pdf")





