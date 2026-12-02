"""Verify the R75 archive, optional upstream replays and publication artifacts."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "artifact-digests.json"
LOCAL = (
    "prior/scope.py", "prior/audit.py", "prior/adaptive.py", "cold/panel75.py", "cold/bench.py",
    "transfer/panel_transfer.py", "transfer/transfer_study.py",
    "multirank/panel_general.py", "multirank/general.py", "withdraw/predict.py", "withdraw/grade.py",
    "withdraw/timing.py", "withdraw/audit.py", "withdraw/guard/measure_guard.py",
    "rivals/rivals.py", "rivals/zero.py", "rivals_cold/influence.py", "rivals_cold/pair_audit.py", "rivals_cold/measure.py",
    "robust/grade.py", "probability/study.py", "probability/audit.py", "solver/audit.py",
)
SOURCES = ("withdraw/project.py", "robust/predict.py", "robust/audit.py", "solver/format_control.py", "optimizer/study.py")
PRESENTATION = ("exhibit/check_rivals.py", "exhibit/check_guidance.py", "exhibit/verify.py", "exhibit/video/record_demo.py", "paper/verify.py")


def inventory():
    data = subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE)
    return sorted(n for n in data.decode().split("\0") if n and n != MANIFEST.name)


def verify_links(path):
    for dest in re.findall(r"\[[^\]\n]*\]\(([^()\s]+)\)",path.read_text("utf-8-sig")):
        target = unquote(dest.split("#")[0])
        if target and "://" not in target and not target.startswith("mailto:"):
            assert (path.parent/target).exists(), (path,target)


def files(seal):
    if seal:
        names=inventory()
        assert {"verify_release.py","REPORT_RU.md","paper/paper.pdf","exhibit/video/walkthrough.mp4",
                "cold/results.json","multirank/results.json","robust/results.json"}<=set(names)
        digests={n:sha256((HERE/n).read_bytes()).hexdigest() for n in names}
        MANIFEST.write_bytes((json.dumps(digests,sort_keys=True,indent=2)+"\n").encode())
    data=json.loads(MANIFEST.read_bytes())
    for name,digest in data.items():
        path=HERE/name
        assert sha256(path.read_bytes()).hexdigest()==digest, name
        if path.suffix==".md":
            verify_links(path)
    if (HERE.parents[1]/".git").exists():
        assert sorted(data)==inventory()
    verify_links(HERE.parents[1]/"docs/progress-report-r75.md")
    return len(data)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal",action="store_true")
    parser.add_argument("--sources",action="store_true")
    parser.add_argument("--presentation",action="store_true")
    args=parser.parse_args()
    size=files(args.seal)
    checks=LOCAL+(SOURCES if args.sources else ())+(PRESENTATION if args.presentation else ())
    for relative in checks:
        script=HERE/relative
        result=subprocess.run([sys.executable,"-B","-X","utf8",script.name,"--verify"],
                              cwd=script.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"{relative}\n{result.stdout.decode('utf8','replace')[-2500:]}")
        print("PASS",relative,flush=True)
    assert files(False)==size
    print(f"Verified {size} files and {len(checks)} replay commands.")


if __name__=="__main__":
    main()
