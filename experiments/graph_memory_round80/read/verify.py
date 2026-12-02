"""Verify the frozen replay, native scoring, upstream inputs and archival query costs."""
import argparse
from collections import Counter

from grade import grade
from predict import HERE, KINDS, STRONG, archived, data, load, previous, replay, save


def audit_archive(write):
    calendar, raw, _, _ = data()
    release = archived.get("data/runs.json", archived.RUN_SHA).json()["runs"]
    gold_sha = load(previous.OLD / "label_manifest.json")["release_file_sha256"]
    native_gold = archived.get("data/benchmark.json", gold_sha).json()
    local_gold = load(STRONG / "gold.json.gz")
    costs = {}
    for (task, run, method), projected in sorted(raw.items()):
        project = calendar[task]["repo"].split("/")[-1]
        native = release[project][method][run - 1]["instances"][task]
        assert native["pred"] == projected["files"] and native["commit"] == projected["run_commit"]
        g = native_gold[project][task]
        assert g["base_commit"] == calendar[task]["base"]
        for kind in KINDS:
            assert sorted(g[kind] or []) == local_gold[task][kind]
        assert native["tokens"] == native["input_tokens"] + native["output_tokens"]
        record = {"rows": 1, **{k: native[k] for k in ("input_tokens", "output_tokens", "tokens")}}
        for key in ("all", project):
            costs.setdefault(method, {}).setdefault(key, Counter()).update(record)
    audit = dict(release_commit=archived.UP.split("/")[-2], runs_sha256=archived.RUN_SHA, gold_sha256=gold_sha,
                 scorer_sha256=archived.SCORER_SHA, projected_agent_rows=len(raw), gold_instances=len(calendar),
                 archived_query_tokens=costs)
    save(HERE / "archive-audit.json", audit, not write)
    print("Release projection and author-recorded token counts", costs)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--upstream", action="store_true", help="Recheck the SHA-pinned release and native scorer")
    cli.add_argument("--record-audit", action="store_true", help="Write the initial archive audit")
    args = cli.parse_args()
    assert not args.record_audit or args.upstream
    replay(True)
    grade(True, args.upstream)
    if args.upstream:
        audit_archive(args.record_audit)
