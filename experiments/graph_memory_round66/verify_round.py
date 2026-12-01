"""Verify the independently frozen model decisions and retrieval results for round 66."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "artifact-digests.json"


def record(name):
    data = (HERE / name).read_bytes()
    if name.endswith(".gz"):
        data = gzip.decompress(data)
    return json.loads(data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory():
    raw = subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE)
    return sorted(item.decode() for item in raw.split(b"\0") if item and item.decode() != MANIFEST.name)


def verify_links(names):
    for name in names:
        if not name.endswith(".md"):
            continue
        path = HERE / name
        for match in re.finditer(r"\[[^\]\n]+\]\(([^\s()]+)\)",path.read_text("utf-8-sig")):
            target = unquote(match[1].split("#")[0])
            if target and "://" not in target and not target.startswith("mailto:"):
                assert (path.parent / target).is_file(), (name,target)


def crosscheck():
    ordering = record("reader_order/results.json")
    assert ordering["unique"]["same_path"] == 138
    assert ordering["unique"]["wins"] == ordering["unique"]["losses"] == 2
    for folder in ("reader_order","reader_evidence"):
        answers = (HERE / folder / "answers.jsonl").read_bytes()
        seal = record(f"{folder}/seal.json")
        assert seal["answers"] == sha256(answers).hexdigest()
        assert seal["unique"] == len(answers.splitlines()) == seal["valid"]
    evidence = record("reader_evidence/results.json")
    assert evidence["scopes"]["all"]["n"] == 87
    assert evidence["scopes"]["varied"]["n"] == 28
    assert len(set(evidence["logical_input_tokens"].values())) == 1
    assert evidence["scopes"]["all"]["hits"]["plain"] == 20
    policies = record("trigger/results.json")["groups"]["all"]["policies"]
    for policy, arm in (("always_real","real"),("always_plain","plain")):
        assert policies[policy]["hits"] == evidence["scopes"]["all"]["hits"][arm]
    assert policies["gated_real"]["queries_with_cards"] == 28
    assert policies["always_real"]["input_tokens"] - policies["gated_real"]["input_tokens"] == 7257
    oko = record("oko/results.json")
    audit = record("oko/audit.json")
    assert oko["queries"] == 345 and len(oko["per_run"]) == 3
    assert sum(r["native_checks"] for r in oko["per_run"]) == 3105
    assert audit["official_metrics_checked"] == 12420
    assert oko["contrasts"]["content-native"]["Recall@5"]["interval"][1] < 0
    assert oko["averages"]["content"]["Recall@20"] == oko["averages"]["native"]["Recall@20"]


def replay():
    checks = [
        ("reader_order","evaluate.py","--verify"),
        ("reader_order","verify_independent.py"),
        ("reader_evidence","audit.py"),
        ("trigger","evaluate.py","--verify"),
        ("oko","replay.py","predict","--verify"),
        ("oko","replay.py","grade","--verify"),
        ("oko","audit.py","--verify")
    ]
    for folder,script,*args in checks:
        completed = subprocess.run([sys.executable,"-B","-X","utf8",script,*args],
                                   cwd=HERE/folder,text=True,encoding="utf-8",capture_output=True)
        if completed.returncode:
            raise RuntimeError(f"{folder}/{script}: {completed.stderr}{completed.stdout}")
        print(f"PASS {folder}/{script} {' '.join(args)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal",action="store_true",help="Snapshot the staged inventory")
    parser.add_argument("--replay",action="store_true",help="Run local independent scoring checks")
    args = parser.parse_args()
    crosscheck()
    if args.replay:
        replay()
    if args.seal:
        names = inventory()
        assert "REPORT_RU.md" in names and "trigger/results.json" in names
        verify_links(names)
        marks = {name:digest(HERE/name) for name in names}
        MANIFEST.write_bytes((json.dumps(marks,indent=2,sort_keys=True)+"\n").encode())
    else:
        marks = record(MANIFEST.name)
        assert all(digest(HERE/k) == v for k,v in marks.items())
        if (HERE.parents[1] / ".git").exists():
            assert sorted(marks) == inventory()
        verify_links(marks)
    print(f"Verified {len(marks)} round artifacts.")


if __name__ == "__main__":
    main()
