"""Verify the frozen sources, real-world Fraction oracle and all four stored builds."""
from hashlib import sha256
import sys
from cohort_external import FILES, HERE, ROUND, read, save
from measure_external import METHODS, args, fingerprint, literal


def check():
    for _, _, f in FILES:
        assert sha256(f.read_bytes()).hexdigest()==read(f.parent/"seal.json")[f.name]
    env=read(HERE/"machine.json")
    for path, digest in env["hashes"].items():
        assert sha256((ROUND.parent/path).read_bytes()).hexdigest()==digest
    data=read(HERE/"raw.json.gz")
    roster=read(HERE/"roster.json.gz")
    assert len({r["task"] for r in roster})==len(roster)
    worlds=0
    for row in roster:
        measured=[m for m in data["memory"] if m["task"]==row["task"]]
        h=data["oracle"][row["task"]]["sha256"]
        assert {m["method"] for m in measured}==set(METHODS) and len(measured)==4
        for m in measured:
            assert m["sha256"]==h and m["added_peak_bytes"]==m["peak_bytes"]-m["prior_peak_bytes"]>=0
        if row["family"]=="synthetic":
            continue
        count=1<<row["g"]
        maps={p:0 for _,files in row["events"] for p in files}
        for mask in range(count):
            p=literal(row["events"],count|mask)
            if p is not None:
                maps[p]|=1<<mask
        assert fingerprint(maps,count)==h
        worlds+=count
    return dict(preexisting_source_hashes_verified=len(FILES),real_worlds_verified_with_fraction=worlds,
                measured_full_builds=len(data["times"]),process_memory_builds=len(data["memory"]),
                sealed_windows=len(roster),works_on_synthetic_subset=sum(v["independent_masks"] for k,v in data["oracle"].items() if k.startswith("sim-")))


if __name__=="__main__":
    result=check()
    save(HERE/"verification.json",result,"--verify" in sys.argv)
    print(result)
