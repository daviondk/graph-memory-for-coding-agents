"""Rebuild the four-page IEEE manuscript and audit its SQL figure and benchmark numbers."""
import argparse
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import fitz
from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
PDF = HERE / "paper.pdf"
sys.path.insert(0, str(ROUND / "exhibit"))
from serve import Archive, DEFAULT, PHASE, PHASE_RIVAL


def sources():
    db = Archive()
    try:
        rows = {mask: db.state(DEFAULT, 6, mask) for mask in (0, 2, 4, 6)}
        assert db.state(DEFAULT, 16, 0)["minimum"] is None
        phase = db.state(PHASE, PHASE_RIVAL, 5, "mentions")
        assert phase["alternatives"] == {"groups": {"mask": 2, "groups": 1, "mentions": 20},
                                         "mentions": {"mask": 5, "groups": 2, "mentions": 16}}
        assert phase["scale"] == 10920 and phase["min_price_at_min_count"] == 20
        assert phase["before"][0]["score"] == 5949 and phase["after"][3]["score"] == 2400
        assert phase["after"][1]["file"] == PHASE_RIVAL and phase["after"][1]["score"] == 3640
    finally:
        db.db.close()
    a = rows[6]
    assert (a["scale"], a["minimum"], a["witness"], a["verified_worlds"]) == (195, 2, 6, 16)
    triple = lambda rr: [(r["file"], r["rank"], r["score"]) for r in rr if r["file"] in (6, 18, 32)]
    assert triple(rows[0]["after"]) == [(18, 1, 273), (32, 2, 65), (6, 3, 65)]
    assert triple(a["after"]) == [(32, 1, 65), (6, 2, 65), (18, 17, 13)]
    assert [rows[i]["after"][0]["score"] for i in (2, 4)] == [208, 78]
    group = {r["group"]: r for r in a["sources"]}
    assert (group[1]["leader"], group[2]["leader"], group[-1]["rival"]) == (65, 195, 65)
    return rows


def figure(path, rows):
    navy = (0.12, 0.20, 0.26)
    teal = (0.03, 0.38, 0.38)
    grey = (0.29, 0.34, 0.38)
    light = (0.82, 0.85, 0.86)
    fontfiles = [os.getenv("PAPER_FIGURE_FONT"), "C:/Windows/Fonts/arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf"]
    font = next((p for p in fontfiles if p and Path(p).is_file()), None)
    if not font:
        raise FileNotFoundError("Set PAPER_FIGURE_FONT to an embeddable TrueType sans-serif font")
    doc = fitz.open()
    page = doc.new_page(width=520, height=119)
    page.insert_font(fontname="Body", fontfile=font)

    def label(x, y, value, size=9, color=navy):
        page.insert_text((x, y), str(value), fontsize=size, fontname="Body", color=color)

    for x, mask, title in ((4, 0, "All sources retained"), (354, 6, "After withdrawing G1 + G2")):
        label(x, 18, title, size=12, color=teal)
        for offset, title in ((0, "Rank"), (40, "File"), (93, "Vote units")):
            label(x + offset, 40, title, size=8, color=grey)
        page.draw_line((x, 46), (x + 151, 46), color=light, width=.8)
        for j, r in enumerate(r for r in rows[mask]["after"] if r["file"] in (18, 32, 6)):
            y = 65 + j * 20
            for dx, val in ((0, r["rank"]), (40, "F" + str(r["file"])), (93, r["score"])):
                label(x + dx, y, val, size=11)
    group = {r["group"]: r for r in rows[6]["sources"]}
    page.draw_rect((174, 4, 334, 115), color=light, fill=(.95, .97, .97), width=.6)
    label(184, 22, "Minimum witness", size=11, color=teal)
    for y, g in ((48, 1), (70, 2)):
        label(184, y, f"G{g} removes {group[g]['leader']} from F18")
    label(184, 101, "F6 loses 0 vote units", color=grey)
    doc.subset_fonts()
    doc.save(path, deflate=True, garbage=4)
    doc.close()


def audit_numbers():
    unit = json.loads((ROUND / "margin/results.json").read_bytes())
    for key, vals in {"short/moatless": [30.02, 76.01, 63.65, 53.41],
                      "short/codestory": [24.62, 57.21, 47.46, 25.29],
                      "natural-long/moatless": [96.72, 228.66, 204.83]}.items():
        names = ["Packed", "Pair", "Conditional", "Worlds"][:len(vals)]
        assert [round(unit[key]["methods_us"][m]["mean"], 2) for m in names] == vals
    short = unit["short/moatless"]
    assert (short["n"], short["rivals"], short["paired_us"]["faster"]) == (73, 2168, 73)
    assert short["radius"] == {"1": 21, "2": 4, "unreachable": 48} and short["ties"] == {"favour": 283, "strict": 29}
    assert [round(x, 2) for x in short["paired_us"]["ci"]] == [-37.98, -29.29]
    assert short["methods_us"]["Worlds"]["p50"] == 17.15 and short["methods_us"]["Packed"]["p50"] == 25.8
    long = unit["natural-long/moatless"]
    assert (long["n"], long["rivals"], long["groups_max"]) == (8, 368, 21)
    sparse = json.loads((ROUND / "margin/sparse/results.json").read_bytes())
    matched = sparse["short/moatless"]
    assert [round(matched["methods"][m]["mean"], 2) for m in ("Packed", "Sparse")] == [30.02, 31.07]
    assert [round(x, 2) for x in matched["sparse_minus_packed"]["ci"]] == [-0.38, 2.66]
    assert [matched["methods"][m]["peak_p95_bytes"] for m in ("Sparse", "Packed")] == [17896, 22708]
    large = sparse["synthetic/2048"]["methods"]
    assert [round(large[m]["mean"] / 1000, 2) for m in ("Sparse", "Packed")] == [5.95, 20.04]
    phases = ROUND / "margin/priced/phases"
    weighted = json.loads((phases / "summary.json").read_bytes())
    for run, vals in (("3", [106, 435, 1593, 1569, 8, 0, 16.42, 18.79]),
                      ("4", [100, 451, 1713, 1671, 12, 1, 17.40, 20.95])):
        a = weighted[run]
        c = a["counts"]
        assert [a["tasks"], c["windows"], c["reachable"], c["certified"], c["unit_subopt"], c.get("strict_count", 0),
                round(a["time_us"]["Certified"]["mean"], 2), round(a["time_us"]["Budget"]["mean"], 2)] == vals
    evidence = json.loads(gzip.decompress((phases / "answers.json.gz").read_bytes()))
    sample = evidence["4-a36f6233e0f21a65ba05-6"]["data"]
    assert [239326631330592, 2, 20, 8, 16, 20, 5, 5, 5] in sample["pairs"]
    plan = json.loads((ROUND / "planner/summary.json").read_bytes())["moatless"]["last"]
    assert [round(plan["times_us"][m]["mean"], 2) for m in ("Cost", "Route")] == [183.57, 219.73]
    assert plan["cost_minus_us"]["Route"]["wins"] == 29 and round(plan["cost_minus_us"]["Route"]["p50"], 2) == 1.35


def english_capture():
    with Image.open(ROUND / "exhibit/phases-en.png") as screen:
        assert screen.size == (1240, 960)
        captured = screen.convert("RGB").crop((44, 346, 1196, 870))
        out = io.BytesIO()
        captured.save(out, format="JPEG", quality=90, optimize=True)
        return out.getvalue()


def verify(pdf):
    sources()
    audit_numbers()
    with fitz.open(pdf) as doc:
        assert len(doc) == 4, f"Expected four IEEE pages, got {len(doc)}"
        for p in doc:
            assert tuple(p.rect) == (0, 0, 612, 792) and len(p.get_text().split()) > 140
            assert all(p.rect.contains(fitz.Rect(w[:4])) for w in p.get_text("words"))
            assert all(doc.extract_font(f[0])[3] for f in p.get_fonts())
        text = " ".join(" ".join(p.get_text() for p in doc).split())
        for word in ("30.02", "63.65", "2,168", "53.41", "16.42", "18.79", "17.40", "20.95",
                     "31.07", "20.04", "183.57", "219.73", "Minimum witness", "G2 removes 195",
                     "ACKNOWLEDGMENTS", "REFERENCES", "OpenAI Codex"):
            assert word in text, word
        assert "??" not in text and "\ufffd" not in text
        assert any(p.get_xobjects() for p in doc)
        with Image.open(io.BytesIO(english_capture())) as expected:
            figures = [f for p in doc for f in p.get_images(full=True) if (f[2], f[3]) == expected.size]
            assert len(figures) == 1
            image_bytes = doc.extract_image(figures[0][0])["image"]
            with Image.open(io.BytesIO(image_bytes)) as embedded:
                difference = ImageChops.difference(embedded.convert("RGB"), expected.convert("RGB"))
                assert max(ImageStat.Stat(difference).mean) < 1, "Embedded screenshot differs from the English exhibit"
    print("Verified four IEEE pages, fonts, vector SQL figure and English screen capture, both witnesses and planner timings.")


def build():
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        figure(tmp / "witness.pdf", sources())
        (tmp / "phase.jpg").write_bytes(english_capture())
        shutil.copyfile(HERE / "paper.tex", tmp / "paper.tex")
        env = dict(os.environ, SOURCE_DATE_EPOCH="1")
        subprocess.run(["tectonic", "--only-cached", "paper.tex"], cwd=tmp, env=env, check=True)
        verify(tmp / "paper.pdf")
        shutil.copyfile(tmp / "paper.pdf", PDF)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--build", action="store_true")
    group.add_argument("--verify", action="store_true")
    if cli.parse_args().build:
        build()
    else:
        verify(PDF)
