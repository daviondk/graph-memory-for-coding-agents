"""Read-only, byte-for-byte regeneration of decisions, outcomes, and metrics."""
import sys
import grade
import schedule
from data import HERE, SRC, digest, read, sources


def main():
    for name, blob in {**schedule.outputs(), **grade.outputs()}.items():
        assert (HERE / name).read_bytes() == blob, name
    pin = read(HERE / "analysis-seal.json")
    assert pin == {n: digest(HERE/n) for n in pin}, "changed analysis artifact"
    sources()
    results = read(HERE / "results.json")
    old = read(SRC / "results.json")["lite"]["results"]
    for local, baseline in (("r60_gate", "full_three"), ("skip", "fusion"), ("full","full"), ("compact","no_edits")):
        v, ref = results["unbudgeted"][local], old[baseline]
        assert (v["n"], v["hits"], v["tokens"], v["output"]) == (99, ref["any"], ref["input"], ref["output"])
    print(f"PASS: {len(results['scenarios'])} scenarios, 12 repository folds, 99 requests, paired replay, CPython {sys.version.split()[0]}")


if __name__ == "__main__":
    main()
