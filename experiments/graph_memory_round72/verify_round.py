"""Verify the R72 artifact, frozen decisions and opt-in exact replays without retiming experiments."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE=Path(__file__).resolve().parent
MANIFEST=HERE/"artifact-digests.json"
REPLAY=(
    "slots/evaluate.py", "slots/second.py", "slots/stress.py", "runnerup/study.py", "runnerup/audit.py",
    "stream/study.py","codec/build.py","codec/audit.py","order_codec/study.py",
    "sql/analyze.py","sql/audit.py","native/predict.py","native/grade.py","native/audit.py",
    "native/alt_predict.py","native/alt_grade.py","native/alt_audit.py",
    "actions/model.py","actions/project.py","actions/grade.py","actions/audit.py",
    "registers/roster.py","registers/forecast.py","registers/grade_reg.py","registers/audit_reg.py","registers/equivalence.py",
    "forks/forecast.py","forks/grade.py","forks/audit.py",
    "registers/interface/make.py","leader/choose.py","leader/project_lead.py","leader/grade_lead.py","leader/audit_lead.py",
    "reader/seal_outputs.py","reader/check.py","reader/published_bounds.py","reader_fusion/forecast.py","reader_fusion/grade.py","reader_fusion/audit.py",
    "demo/make.py","paper/verify.py",
)
SOLVER=("solver/audit72.py","solver/grade72.py","solver/generated72.py","solver/reference72.py")
MEDIA=("registers/interface/check.py","demo/check.py","demo/video/record_demo.py","paper/verify.py")
SOURCES=("retrieval/forecast.py","retrieval/reference_control.py","retrieval/grade.py","retrieval/check.py",
         "reader/packs.py","reader/audit_inputs.py","reader/grade.py","paths/measure.py",
         "actions/project.py --fetch","registers/forecast.py --fetch","leader/project_lead.py --fetch","native/extract.py","native/alt_extract.py")
SMT=("smt/audit.py",)
NATIVE={"extract.py","alt_extract.py","predict.py","grade.py","audit.py","alt_predict.py","alt_grade.py","alt_audit.py"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    path=HERE/path
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def inventory():
    data=subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE)
    return sorted(p for p in (v.decode("utf8") for v in data.split(b"\0") if v) if p!=MANIFEST.name)


def check_links(names, creating_manifest=False):
    for name in names:
        if not name.endswith(".md"):
            continue
        path=HERE/name
        for match in re.finditer(r"\[[^\]\n]+\]\(([^()\s]+)\)",path.read_text("utf-8-sig")):
            target=unquote(match[1].split("#")[0])
            if target and "://" not in target and not target.startswith("mailto:"):
                destination = (path.parent/target).resolve()
                if creating_manifest and destination == MANIFEST:
                    continue
                assert destination.exists(), (name,target)


def sealed(folder,pairs):
    for local,want in pairs.items():
        assert digest(HERE/folder/local)==want,(folder,local)


def crosscheck():
    for path in ("solver/decision-seal.json","native/prediction-seal.json","native/alt-seal.json",
                 "actions/seal.json","registers/seal.json","forks/seal.json","leader/seal.json","reader/output-seal.json","retrieval/seal.json"):
        sealed(Path(path).parent,read(path))
    solver_inputs=read("solver/input-seal.json")
    for section in ("public","parents"):
        sealed("solver",solver_inputs[section])
    for name in ("local","parents","public"):
        assert solver_inputs[name]
    packs=read("reader/packs.json.gz")
    assert packs["source_sha"]==read("retrieval/seal.json")["predictions.json.gz"]
    assert read("reader_fusion/predictions.json.gz")["answers_sha"]==read("reader/output-seal.json")["answers.jsonl"]
    raw=read("slots/summary.json")
    assert [(raw[k+"/independent"]["common"]["windows"],raw[k+"/independent"]["common"]["holes"]) for k in "234"]==[(487,158),(435,115),(451,118)]
    reduction=read("slots/reduction.json.gz")
    assert (reduction["instances"],reduction["positive"],reduction["worlds"])==(304,176,12576)
    runner=[v["counts"] for k,v in read("runnerup/results.json")["panels"].items() if k.endswith("/independent")]
    assert [sum(v[t] for v in runner) for t in ("eligible_targets","second","shared_rank_evaluations","oracle_worlds")]==[5744,1150,707,157477]
    stream=read("stream/results.json")
    assert [sum(stream[r+"/H16"][key] for r in "234") for key in
            ("windows","worlds","anchor_cells","class_cells","hot_ids","raw_ids","source_occurrences")]==[1373,157477,12693,15385,10157,18499,23020]
    ordered=read("order_codec/results.json")
    assert ordered["answers"]==8*sum(ordered["worlds"].values())==3061344
    for folder,result,field in (("order_codec",ordered,"bytes_sha256"),("codec",read("codec/results.json"),"container_sha256")):
        data=gzip.decompress((HERE/folder/"records.bin.gz").read_bytes())
        assert sha256(data).hexdigest()==result[field]
    paths=read("paths/results.json")
    assert [paths["summaries"]["all/"+k]["bytes"] for k in ("standalone/raw","standalone/exact","shared/raw","shared/exact")]==[78172,50370,78378,78143]
    assert sum(v for k,v in paths["checks"].items() if k.endswith("/answers"))==1125768
    sql=read("sql/audit.json")
    assert (sql["sessions"],sql["worlds"],sql["top3_checks"],sql["second_set_checks"])==(308,95821,191642,616)
    checks=read("smt/verification.json")
    sealed("smt",checks["sha256"])
    assert (checks["true_queries"],checks["false_queries"])==(35,5)
    native=read("native/results.json")["pooled"]
    assert (native["action_n"],native["selected"],native["branching_records"])==(221,39,0)
    alt=read("native/alt-results.json")
    assert len(alt)==2 and sum(v["all_actions"]["n"] for v in alt.values())==91
    actions=read("actions/results.json")
    stats=actions["all"]
    assert (actions["selected"],actions["total_nodes_predicted"],stats["n"],stats["metrics"]["typed"]["hit3"],stats["metrics"]["all"]["hit3"])==(71,1596,457,297,295)
    reg=read("registers/results.json")
    assert (reg["selected"],reg["available"],reg["full"]["n"],reg["full"]["tasks"])==(61,61,415,58)
    assert [reg["full"]["metrics"][m]["hit3"] for m in ("full","k3","lru9","k2","k1")]==[282,282,276,272,247]
    assert reg["footprint"]["3"]["total_refs"]["sum"]==7901 and reg["footprint"]["full_raw"]["sum"]==36869
    assert (reg["comparisons"]["full"]["wins"],reg["comparisons"]["full"]["losses"],reg["comparisons"]["full"]["changed_lists"])==(0,0,15)
    eq=read("registers/equivalence.json")
    assert (eq["transition_checks"],eq["request_checks"])==(61247,17808)
    sealed("",read("registers/roster.json.gz")["sources"])
    forks=read("forks/results.json")
    branch_inputs=read("forks/source.json.gz")
    for group in ("actions","registers"):
        unit=branch_inputs[group]
        sealed(group,unit["inputs"])
        assert digest(HERE/group/"seal.json")==unit["source_seal"]
        assert len(unit["roster"])==forks[group]["summary"]["tasks"]
    assert set(branch_inputs["actions"]["roster"]).isdisjoint(branch_inputs["registers"]["roster"])
    for metric,total in forks["combined"]["summary"].items():
        assert total==sum(forks[g]["summary"].get(metric,0) for g in ("actions","registers"))
    summary=forks["combined"]["summary"]
    assert [summary[k] for k in ("tasks","valid_nodes","branched_tasks","leaves","independent_timestamps")]==[132,3148,5,138,0]
    for policy,expect in (("search_vote",338),("touch_touch_last",575)):
        part=forks["combined"]["methods"][policy]["pred"]
        assert part["confirmed"]["flat_h3"]==part["confirmed"]["local_h3"]==expect
        assert part["confirmed"]["n"]==872 and part["confirmed_with_side"]["n"]==0
    assert read("forks/audit.json")["checked_rank_pairs_and_origins"]==12592
    reg_ui=read("registers/interface/verification.json")
    sealed("registers",{"forecasts.json.gz":reg_ui["frozen_forecasts_sha256"],"interface/register-memory.html":reg_ui["html_sha256"]})
    for device in ("desktop","mobile"):
        obs=reg_ui[device]
        assert [obs[k] for k in ("prefixes","frozen_rankings","hidden_revealed_pairs")]==[18,144,36]
        sealed("registers/interface",{"preview-"+device+".png":obs["png_sha256"]})
    lead=read("leader/results.json")
    for tag,n,h1,promoted,h3 in (("codestory",577,329,324,430),("moat61",415,205,228,282),("moat71",457,220,235,297)):
        obs=lead[tag]["primary"]
        assert obs["n"]==n and [obs["modes"][m]["hit1"] for m in ("typed","promoted")]==[h1,promoted]
        assert obs["modes"]["typed"]["hit3"]==obs["modes"]["promoted"]["hit3"]==h3
    sealed("",read("leader/roster.json.gz")["sources"])
    retrieval=read("retrieval/results.json")
    assert retrieval["n"]==99 and [retrieval["metrics"][m]["hit1"] for m in ("linked","flat","rrf")]==[56,55,60]
    reader=read("reader/results.json")["itt"]["metrics"]
    assert [reader[m]["hit1"] for m in ("rrf","text","recent","selected")]==[60,75,76,76]
    for mode,cells in read("reader/published-bounds.json").items():
        ours=reader[mode]["first_relation_match1"]
        assert cells and all(row["wins"]+row["both"]==ours and row["losses"]+row["both"]==68 and
                             sum(row[k] for k in ("both","wins","losses","neither"))==99 for row in cells)
    fusion=read("reader_fusion/results.json")
    assert fusion["changed_choice"]["recent"]==0 and fusion["metrics"]["fusion"]==fusion["metrics"]["recent"]
    base,gen=read("solver/results.json"),read("solver/generated-results.json")
    assert (base["receipts"],base["tasks"],base["files"],gen["covered"],gen["files"])==(99,32,85,32,512)
    assert gen["summary"]["line"]["generated"]==gen["summary"]["conditional"]["generated"]==8
    media=read("demo/video/verification.json")
    assert media["decoded_full_file"] and len(media["verified_scenes"])==4
    sealed("demo",{"exact-position.html":media["html_sha256"],"video/walkthrough.mp4":media["file_sha256"],"video/captions.srt":media["captions_sha256"]})
    browser=read("demo/verification.json")
    for k in ("desktop","mobile"):
        assert browser[k]["scopes"]==190 and browser[k]["active_states"]==468
        sealed("demo",{"preview-"+k+".png":browser[k]["png_sha256"]})
    pdf=read("paper/verification.json")
    assert len(pdf["pages"])==4
    sealed("",pdf["input_sha"])
    sealed("paper",{"paper.pdf":pdf["pdf_sha"]})


def native_check(script):
    # The archived native programs call a writer even when given --verify.
    # Interpose a comparison before importing them, never writing release files.
    assert script in NATIVE
    import runpy
    sys.path.insert(0,str(HERE/"native"))
    import cohort
    compared=[]
    def expect(path,value):
        assert cohort.read(path)==json.loads(json.dumps(value)),path.name
        compared.append(path.name)
    cohort.save=expect
    runpy.run_path(str(HERE/"native"/script),run_name="__main__")
    assert compared
    print("Compared",*compared)


def check_process(commands):
    for command in commands:
        script,*args=command.split()
        path=HERE/script
        if path.parent.name=="native":
            argv=[sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),"--native-readonly",path.name]
        else:
            argv=[sys.executable,"-B","-X","utf8",path.name,*args,"--verify"]
        res=subprocess.run(argv,cwd=path.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if res.returncode:
            raise RuntimeError(command+"\n"+res.stdout.decode("utf-8","replace")[-6000:])
        print("PASS",command,flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--seal",action="store_true",help="After final staging, record the tracked R72 working-file hashes")
    mode.add_argument("--check-only",action="store_true",help="Run substantive checks before inventory has been sealed")
    for flag,helptext in (("replay","Local offline replay from stored observations, including the paper"),
                          ("solver","CPU CodeContests regrading; local panel/tokens and network needed for the upstream test release"),
                          ("smt","Verify the external PB solver; prepare pinned library with smt/install_z3.py first"),
                          ("media","Verify desktop/mobile Chromium, video+audio and PDF"),
                          ("sources","Reconstruct retrieval/reader from pinned local upstream caches and refetch named/held-out traces")):
        parser.add_argument("--"+flag,action="store_true",help=helptext)
    parser.add_argument("--native-readonly",choices=sorted(NATIVE),help=argparse.SUPPRESS)
    options=parser.parse_args()
    if options.native_readonly:
        native_check(options.native_readonly)
        return
    crosscheck()
    seen=set()
    for flag,commands in (("replay",REPLAY),("solver",SOLVER),("media",MEDIA),("smt",SMT),("sources",SOURCES)):
        if getattr(options,flag):
            todo=[c for c in commands if c not in seen]
            check_process(todo)
            seen.update(todo)
    if seen:
        crosscheck()
    if options.check_only:
        print(f"Passed declared evidence and seals, and {len(seen)} replay commands; inventory was not requested.")
        return
    if options.seal:
        names=inventory()
        assert "REPORT_RU.md" in names and "paper/paper.pdf" in names and "verify_round.py" in names
        check_links(names, creating_manifest=True)
        marks={p:digest(HERE/p) for p in names}
        MANIFEST.write_bytes((json.dumps(marks,sort_keys=True,indent=2)+"\n").encode())
    else:
        marks=read(MANIFEST.name)
        sealed("",marks)
        if (HERE.parents[1]/".git").exists():
            assert sorted(marks)==inventory()
        check_links(marks)
    print(f"Verified {len(marks)} tracked R72 artifacts and {len(seen)} replay commands.")


if __name__=="__main__":
    main()
