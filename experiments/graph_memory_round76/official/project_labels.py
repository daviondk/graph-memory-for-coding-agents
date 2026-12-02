"""Run after prediction freeze. Project only file labels from the two pinned datasets."""
from io import BytesIO
import json
import re
import pyarrow.parquet as pq

from predict import ROOT, ISS, digest, fetch, load_rows, save_rows

GOLD = ("https://huggingface.co/datasets/czlll/SWE-bench_Lite/resolve/"
        "97f9af8814fe7eb15dcd9b2abaa9010e1eadda63/data/test-00000-of-00001.parquet")


def main():
    allowed = {r["id"] for r in load_rows("predictions.jsonl.gz")}
    loc_raw = fetch(GOLD)
    table = pq.read_table(BytesIO(loc_raw), columns=["instance_id", "edit_functions"])
    # Mirrors benchmark's file-level label extraction.
    loc = {r["instance_id"]: list(dict.fromkeys(f.split(":")[0] for f in r["edit_functions"]))
           for r in table.to_pylist() if r["instance_id"] in allowed}
    iss_raw = fetch(ISS + "issueloc_bench_manifest/labels/transformed_swe_bench.jsonl")
    issue = {}
    for r in map(json.loads, iss_raw.splitlines()):
        stem, pr, _ = re.fullmatch(r"(.+)__pr(\d+)__([0-9a-f]+)", r["instance_id"]).groups()
        key = stem + "-" + pr
        if key in allowed:
            assert key not in issue, key
            issue[key] = r["gold_files"]
    assert len(loc) == table.num_rows and len(issue) == 93, (len(loc), len(issue))
    digest_labels = save_rows("file_labels.jsonl.gz", [{"id": k, **({"loc": loc[k]} if k in loc else {}),
                     **({"issue": issue[k]} if k in issue else {})} for k in sorted(allowed)])
    manifest = {"loc_parquet_sha256": digest(loc_raw), "issue_manifest_sha256": digest(iss_raw),
                "projection_jsonl_sha256": digest_labels, "loc_rows": len(loc), "issue_rows": len(issue)}
    (ROOT / "label_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(manifest)


if __name__ == "__main__":
    main()
