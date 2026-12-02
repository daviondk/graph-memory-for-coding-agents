"""Inject a locally anonymized real case into the standalone HTML document."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def case():
    source = json.loads((HERE.parent / "examples.json").read_bytes())["occurrences"]
    names = sorted({name for _, row in source["events"] for name in row})
    ids = {name:i + 1 for i,name in enumerate(names)}
    return dict(events=[[width, [ids[p] for p in paths]] for width,paths in source["events"]],
                optional=source["optional_event_masks"], fixed=source["fixed_event_mask"],
                target=ids[source["file"]])


def main():
    marker = "__CASE_JSON__"
    template = (HERE / "template.html").read_text(encoding="utf-8")
    assert template.count(marker) == 1
    page = template.replace(marker, json.dumps(case(), separators=(",",":")))
    path = HERE / "index.html"
    raw = page.encode()
    if "--verify" in sys.argv:
        assert raw == path.read_bytes()
    else:
        path.write_bytes(raw)


if __name__ == "__main__":
    main()
