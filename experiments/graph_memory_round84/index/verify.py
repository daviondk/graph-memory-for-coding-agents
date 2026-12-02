"""Verify calibration, test timings, SQLite contents and causal routing with no new measurements."""
import argparse
import subprocess
import sys

import study


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true", help="explicit spelling of the default check")
    cli.parse_args()
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in ("train.py","grade.py"):
        subprocess.run([sys.executable,"-B",str(study.HERE/name),"--verify"], check=True)
    env = study.read("environment.json")
    assert env["repeats"] == 8 and env["page_bytes"] == 4096 and env["gc_during_timing"] is False
    assert all(env[key] for key in ("python","sqlite","numpy","os","clock"))
    study.synthetic()
    result = study.read("results.json")
    for p,r in result.items():
        coverage = r["coverage"]
        assert sum(coverage["width_histogram"].values()) == coverage["sources"]
        assert sum(int(n)*count for n,count in coverage["reads_per_source"].items()) == coverage["requests"]
        assert all(m["raw_latency_observations"] == 4*coverage["requests"] for m in r["methods"].values())
    n = sum(r["coverage"]["requests"] for r in result.values())
    print(n*4, "literal ordered answers on four physical plans,", 4*n*4, "retained read-latency observations")

