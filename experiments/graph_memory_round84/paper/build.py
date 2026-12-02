"""Build the English demo paper and verify the evidence behind the tables."""
import argparse
from fractions import Fraction
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unicodedata

import fitz
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
FIGURES = {
    "query.png": ("exhibit/preview.webp", (83, 570, 1196, 818)),
    "history.png": ("history_view/snapshot.webp", (12, 318, 378, 756)),
}


def read(name):
    path = ROUND / name
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def check(test, why):
    if not test:
        raise ValueError(why)


def claims():
    ledger = read("general/ledger.json.gz")
    tasks = [r for k, r in sorted(ledger.items()) if k.startswith("Cursor3/")]
    expected = {"Fused": (1013, 73740, 104876), "Adaptive": (962, 57567, 80839),
                "UniformParts": (605, 32645, 50205), "PlusByte": (605, 30872, 48432)}
    for method, counts in expected.items():
        metrics = [r["modes"][method]["metrics"] for r in tasks]
        check(tuple(sum(m.get(f, 0) for m in metrics) for f in ("sql", "blob_bytes", "modeled_bytes"))
              == counts, method + " table totals")
        check(all(m["modeled_bytes"] == 16*m["sql"] + 8*m["rows"] + m["blob_bytes"] for m in metrics),
              method + " byte accounting")
    demand = {k: sum(t["demand"].get(k, 0) for t in tasks) for k in ("reads", "old_only", "multiple", "answer_rows")}
    check(list(demand.values()) == [1013, 366, 424, 1866], "projected demand")
    for mode, blobs in (("PlusByte", 6358), ("UniformParts", 80543)):
        check(sum(t["modes"][mode]["pooled"].get("variant_blob_bytes", 0) for t in tasks) == blobs, "stored variants")
        check(sum(t["modes"][mode]["metrics"]["rows"] for t in tasks) == 985, "remote rows")
        check(sum(t["modes"][mode]["computed"].get("computed_raw_input_bytes", 0) for t in tasks) == 61407,
              "computed-on-read input")
    active = [t for t in tasks if t["demand"]["reads"]]
    groups = sorted({t["project"] for t in active})
    ids = [groups.index(t["project"]) for t in active]
    delta = np.array([(t["modes"]["PlusByte"]["metrics"]["modeled_bytes"]
                       - t["modes"]["UniformParts"]["metrics"]["modeled_bytes"])/t["demand"]["reads"]
                      for t in active])
    check((len(delta), sum(delta < 0), sum(delta == 0)) == (57, 54, 3), "matched tasks")
    sample = np.random.default_rng(840625).integers(len(groups), size=(10000, len(groups)))
    draws = np.bincount(ids, weights=delta)[sample].sum(axis=1)/np.bincount(ids)[sample].sum(axis=1)
    check(np.allclose([delta.mean(), *np.quantile(draws, [.025, .975])], [-1.682, -2.212, -1.152], atol=.00051),
          "project-bootstrap interval")
    theory = read("theory/results.json")["production"]["Adaptive"]["exact"]
    check(round(100*float(Fraction(theory["coverage"])), 6) == 2.045158, "possible probes")
    check(round(100*float(Fraction(theory["lower_one_byte"])), 6) == 1.953125, "one-byte lower bound")


def pdf_checks(path):
    with fitz.open(path) as doc:
        check(2 <= len(doc) <= 4, "page limit")
        for page in doc:
            check(tuple(page.rect) == (0, 0, 612, 792), "US Letter")
            check(all(page.rect.contains(fitz.Rect(w[:4])) for w in page.get_text("words")), "content bounds")
            check(all(doc.extract_font(f[0])[3] for f in page.get_fonts()), "fonts must be embedded")
            check(len(page.get_text().split()) >= 80, "sparsely populated page")
        extracted = unicodedata.normalize("NFKC", " ".join(page.get_text() for page in doc))
        for value in ("30,872", "32,645", "48,432", "50,205", "1.953125%", "2.045158%", "1.682",
                      "2.212", "1.152", "61,407", "6,358", "80,543", "1,866", "OpenAI Codex", "REFERENCES"):
            check(value in extracted, "missing paper text " + value)
        check("??" not in extracted and "\ufffd" not in extracted, "unresolved reference")
        links = [link.get("uri", "") for page in doc for link in page.get_links()]
        for url in ("0803.3693", "1504.00553", "abadiicde2007", "membership-testers",
                    "cdae27cdd16673f0c682871ad55d325f24cc7020", "graph_memory_round84"):
            check(any(url in link for link in links), "missing hyperlink " + url)
        shapes = [im[2:4] for page in doc for im in page.get_images()]
        for _, (left, top, right, bottom) in FIGURES.values():
            check((right-left, bottom-top) in shapes, "missing screenshot")
        print(f"Verified the historical rows, replies, task contrasts, bound and {len(doc)} PDF pages.")


def build():
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        target = Path(name)
        shutil.copyfile(HERE / "paper.tex", target / "paper.tex")
        for output, (source, box) in FIGURES.items():
            with Image.open(ROUND / source) as screenshot:
                screenshot.crop(box).save(target / output)
        subprocess.run(["tectonic", "--only-cached", "paper.tex"], cwd=target, check=True,
                       env=dict(os.environ, SOURCE_DATE_EPOCH="1"))
        pdf_checks(target / "paper.pdf")
        shutil.copyfile(target / "paper.pdf", HERE / "paper.pdf")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    claims()
    if args.build:
        build()
    else:
        pdf_checks(HERE / "paper.pdf")
