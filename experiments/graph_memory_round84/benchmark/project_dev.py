"""Export allowed development labels; skip every other record before JSON decoding."""
import argparse
import json
import re
from common import cohorts, persist, prior_bytes


def project():
    allowed = set(cohorts()["dev"])
    # This pinned R83 format is an array of flat objects containing scalars and arrays.
    # Match object boundaries as bytes. No held-out gold arrays enter a Python JSON object.
    data = prior_bytes("labels.json.gz").strip()
    assert data.startswith(b"[") and data.endswith(b"]")
    offset, result, count = 1, {}, 0
    for i, record in enumerate(re.finditer(rb"\{[^{}]*\}", data)):
        assert data[offset:record.start()] == (b"," if i else b"")
        offset, count = record.end(), i + 1
        if i not in allowed:
            continue
        item = json.loads(record.group())
        assert item["row"] == i and item["split"] == "dev" and not item["abs"] and item["declared"]
        result[str(i)] = [item["component"], item["declared"]]
    assert data[offset:] == b"]" and count == 500 and set(map(int, result)) == allowed
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    persist("train.json.gz", project(), cli.parse_args().verify)
