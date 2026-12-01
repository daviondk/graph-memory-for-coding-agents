"""Physically repeat a deterministic one-project sample per panel in a fresh directory."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from run_points import HERE, PANELS, EXP, load, study


def check():
    panels = {p: (EXP/folder/"events.json.gz","frames.json.gz") for p,folder in PANELS.items()}
    for panel, folder, archive in (("new","panel","new-frames.json.gz"),
                                    ("confirmation","confirmation","confirm-frames.json.gz")):
        panels[panel] = (HERE.parent/folder/"events.json.gz",archive)
    checked = {}
    with TemporaryDirectory(dir=HERE) as tmp:
        for panel,(source,archive) in panels.items():
            repo,stream = min(load(source).items(),key=lambda item:sha256(item[0].encode()).digest())
            replay = study((panel,repo,stream),scratch=Path(tmp))
            raw = load(HERE/archive)["cases"]
            assert len(replay) == 16
            assert all(case == raw[name] for name,case in replay.items())
            checked[panel] = (repo,len(replay),sum(len(case["rows"]) for case in replay.values()))
    return checked


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    evidence=(json.dumps(check(),sort_keys=True,indent=2)+"\n").encode()
    log=HERE/"repeat.json"
    if args.verify:
        assert log.read_bytes()==evidence
    else:
        log.write_bytes(evidence)
    print(evidence.decode())
