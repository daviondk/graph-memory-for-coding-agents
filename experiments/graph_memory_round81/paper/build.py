"""Rebuild the four-page demo paper and verify its figures and archived results offline."""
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
import unicodedata

import fitz
from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
PDF = HERE / "paper.pdf"
sys.path.insert(0, str(ROUND / "exhibit"))
from serve import load


def source(path):
    p = ROUND / path
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == ".gz" else data)


def observations():
    scenes = load()
    try:
        first, second = scenes.values()
        worlds = [first.query("leader", "mentions", 0, m) for m in range(4)]
        assert [x["aliases"][x["current_rank"][0]["id"]] for x in worlds] == ["F1", "F1", "F2", "F1"]
        assert [x["current_rank"][0]["score"] for x in worlds] == [7, 49, 21, 55]
        assert worlds[0]["scale"] == 42 and worlds[0]["fixed_price"] == 6 and worlds[0]["worst"] == 2
        leader = first.query("leader", "mentions", 1, 1)
        assert (leader["compatible"], leader["failures"], leader["optimum"]["mentions"]) == (2, 0, 1)
        unordered = second.query("set", "mentions", 3, 3)
        ordered = second.query("ordered", "mentions", 3, 3)
        assert (unordered["compatible"], unordered["failures"], ordered["failures"]) == (2, 0, 1)
        assert (unordered["optimum"]["mask"], ordered["optimum"]["mask"]) == (3, 7)
        assert (unordered["fixed_price"], unordered["optimum"]["mentions"], ordered["optimum"]["mentions"]) == (3, 4, 31)
        assert ordered["scale"] == 546
        assert [(ordered["aliases"][x["id"]], x["score"], x["last"]) for x in ordered["current_rank"][:3]] == [
            ("F1", 455, 73), ("F3", 273, 30), ("F2", 273, 29)]
        assert [x["score"] for x in ordered["full_rank"][:3]] == [455, 312, 273]
        return worlds
    finally:
        for scene in scenes.values():
            scene.db.close()


def audit_results():
    leaders = source("protect/results.json")
    lists = source("protect/shortlist/results.json")
    answers = source("protect/shortlist/answers.json.gz")
    for panel, expected in {
        "3": (435, 106, 2699, 56, 2442, 2818, .617, .351, .928, 40, 16, 268),
        "4": (451, 100, 7268, 65, 2216, 2588, .530, .327, .767, 203, 35, 281),
        "moatless": (73, 73, 700, 9, 539, 606, .918, .247, 1.753, 20, 8, 48),
        "codestory": (7, 7, 40, 0, 28, 28, 0, 0, 0, 2, 1, 4),
    }.items():
        s = lists[panel]
        c, p = s["counts"], leaders[panel]["counts"]
        actual = (c["windows"], s["tasks"], c["worlds"], c["strict"], c["set_minimum"], c["ordered_minimum"],
                  round(s["ordered_minus_set"], 3), *(round(x, 3) for x in s["ci"]),
                  p["false_nominal"], p["affected_nominal"], p["zero_protection"])
        assert actual == expected, (panel, actual)
        assert p["exact_cheaper"] == c["ordered_exact_wins"] == c["set_exact_wins"] == 0
        rows = [r for r in answers.values() if r["panel"] == panel]
        for name in ("set", "ordered"):
            assert sum(r[name]["minimum"] for r in rows) == c[name + "_minimum"]
        assert sum(r["set"]["minimum"] < r["ordered"]["minimum"] for r in rows) == c["strict"]
    c = lists["3"]["counts"]
    assert [c[k] for k in ("set_constraints", "set_reduced", "ordered_constraints", "ordered_reduced",
                            "set_cert_positive", "set_positive", "ordered_cert_positive", "ordered_positive")] == [
                                6563, 403, 3040, 417, 162, 247, 151, 262]
    sql = source("sql/results.json")["moatless"]["all"]
    assert [round(sql["times_us"][k]["mean"], 2) for k in ("PrefixSQL", "LeaderWorldsSQL", "PackedPy")] == [55.58, 65.84, 31.12]


def world_figure(dest, worlds):
    """Draw four retained worlds. Both the winners and vote totals come from SQLite."""
    fonts = [os.getenv("PAPER_FIGURE_FONT"), "C:/Windows/Fonts/arial.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf"]
    font = next((p for p in fonts if p and Path(p).exists()), None)
    if not font:
        raise FileNotFoundError("Set PAPER_FIGURE_FONT to an embeddable TrueType sans-serif")
    with fitz.open() as doc:
        page = doc.new_page(width=248, height=157)
        page.insert_font(fontname="Body", fontfile=font)
        navy, muted = (.08,.17,.22), (.31,.35,.38)
        teal, pale = (.03,.38,.35), (.90,.96,.94)
        red, rose = (.57,.22,.11), (.99,.94,.90)
        coords = [(74,109), (3,57), (145,57), (74,5)]
        for a,b in ((0,1),(0,2),(1,3),(2,3)):
            xa,ya = coords[a]
            xb,yb = coords[b]
            page.draw_line((xa+49,ya),(xb+49,yb+39),color=muted,width=1)
        for m, (x,y) in enumerate(coords):
            entry = worlds[m]
            row = entry["current_rank"][0]
            alias = entry["aliases"][row["id"]]
            color, fill = (red,rose) if alias != "F1" else (teal,pale)
            page.draw_rect((x,y,x+98,y+39),color=color,fill=fill,width=.8)
            keep = ["Fixed only", "Keep G0", "Keep G1", "Keep G0 + G1"][m]
            page.insert_text((x+7,y+15),keep,fontsize=9.6,fontname="Body",color=navy)
            page.insert_text((x+7,y+30),f"{alias} leads with {row['score']}",fontsize=8.5,fontname="Body",color=color)
        doc.subset_fonts()
        doc.save(dest, garbage=4, deflate=True)


def capture():
    screen_path = ROUND / "exhibit/shortlist-en.png"
    with Image.open(screen_path) as im:
        assert im.size == (1240, 960)
        # Retain both verdicts, the graph, the rankings and the G2 controls.
        box = (43, 281, 1197, 949)
        dst = io.BytesIO()
        im.convert("RGB").crop(box).save(dst, format="JPEG", optimize=True, quality=91)
        return dst.getvalue()


def verify(path):
    observations()
    audit_results()
    with fitz.open(path) as doc:
        assert len(doc) == 4, f"Expected four pages; got {len(doc)}"
        for page in doc:
            assert tuple(page.rect) == (0, 0, 612, 792)
            assert all(page.rect.contains(fitz.Rect(w[:4])) for w in page.get_text("words"))
            assert all(doc.extract_font(f[0])[3] for f in page.get_fonts())
            assert len(page.get_text().split()) > 120
        whole = unicodedata.normalize("NFKC", " ".join(" ".join(p.get_text() for p in doc).split()))
        for term in ("F2 leads with 21", "0.617", "0.530", "6,563", "2,442", "2,818",
                     "55.58", "65.84", "31.12", "sufficient", "ACKNOWLEDGMENTS", "OpenAI Codex", "REFERENCES"):
            assert term in whole, term
        assert "??" not in whole and "\ufffd" not in whole
        links = [l.get("uri","") for page in doc for l in page.get_links()]
        numeric = "cd6ff717be9a18e281fc471d54e61f8f6c9e49f7/experiments/graph_memory_round81"
        exhibit = "dd0c1994bfc51d0fee62d9fefb52ac1a2719870f/experiments/graph_memory_round81/exhibit"
        for part in ("s10849-022-09377-8", "AAAI/article/view/3964", "2016/83", "1265530.1265535",
                     "2505.20411", "cdae27cdd16673f0c682871ad55d325f24cc7020", numeric + "/protect",
                     numeric + "/sql", exhibit):
            assert any(part in url for url in links), part
        with Image.open(io.BytesIO(capture())) as expected:
            matches = [f for p in doc for f in p.get_images(full=True) if (f[2],f[3]) == expected.size]
            assert len(matches) == 1
            with Image.open(io.BytesIO(doc.extract_image(matches[0][0])["image"])) as rendered:
                diff = ImageChops.difference(rendered.convert("RGB"), expected.convert("RGB"))
                assert max(ImageStat.Stat(diff).mean) < 1
    print("Verified four IEEE pages, citations, scene queries, empirical costs, vector figure and English screen capture.")


def build():
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        world_figure(tmp / "worlds.pdf", observations())
        (tmp / "shortlist.jpg").write_bytes(capture())
        shutil.copyfile(HERE / "paper.tex", tmp / "paper.tex")
        subprocess.run(["tectonic","--only-cached","paper.tex"], cwd=tmp,
                       env=dict(os.environ, SOURCE_DATE_EPOCH="1"), check=True)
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
