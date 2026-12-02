"""Build the offline demonstration from real, anonymized source lists and expected witness data."""
import argparse
import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCENES = (("lite/new guarantee", "A guarantee appears", "SWE-ContextBench Lite"),
          ("lite/no longer possible", "A possibility disappears", "SWE-ContextBench Lite"),
          ("swe_agent/no longer possible", "An external trace", "SWE-agent"))


def render():
    examples = json.loads((HERE.parent / "groups/results.json").read_bytes())["examples"]
    scenes = []
    for key, title, source in SCENES:
        row = examples[key]
        scenes.append(dict(title=title, corpus=source, events=row["events"], stamps=row["stamps"],
                           blocks=row["blocks"], fixed=row["required"], file=row["file"],
                           independent=row["independent"], expected=row["grouped"], session=row["session"]))
    template = (HERE / "template.html").read_text("utf-8")
    page = template.replace("/*DATA*/null", json.dumps(scenes,separators=(",",":"))).replace(
        "/*SCRIPT*/", (HERE/"app.js").read_text("utf-8").strip())
    return page.encode("utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    page = render()
    dest = HERE / "grouped-replay.html"
    if args.verify:
        assert dest.read_bytes() == page
    else:
        dest.write_bytes(page)
    print(sha256(page).hexdigest())
