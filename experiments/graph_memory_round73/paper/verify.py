"""Replay the numerical and visual claims of the four-page camera-ready-format draft."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

import pymupdf
from PIL import Image, ImageChops

from figure import CROP

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
INPUTS = [
    "service/service-desktop.png", "service/verification.json",
    "position/witnesses.json.gz", "position/timing-summary.json", "position/raw-timing.json.gz",
    "position/timing-environment.json", "position/audit-summary.json", "bitmap/audit.json",
    "bitmap/summary.json", "bitmap/raw.json.gz", "bitmap/roster.json.gz", "bitmap/environment.json",
    "bitmap_external/verification.json", "bitmap_external/results.json",
    "explain/per-file.json.gz", "explain/summary.json", "explain/interface-verification.json",
    "prior/matching.json", "prior/width-two.json",
    "paper/interface.png", "paper/paper.tex",
]


def read(path):
    data = (ROUND / path).read_bytes()
    if path.endswith(".gz"):
        data = gzip.decompress(data)
    return json.loads(data)


def digest(data):
    return sha256(data).hexdigest()


def quantile(values, q):
    data = sorted(values)
    position = (len(data) - 1) * q
    bottom = int(position)
    return data[bottom] + (position - bottom) * (data[min(bottom + 1, len(data) - 1)] - data[bottom])


def example():
    import sys
    sys.path.insert(0, str(ROUND / "position"))
    from panel import policies, windows
    found = {}
    for w in windows():
        if (w["run"], w["session"], w["stop"]) not in (
            ("3", "0c0c9303ff9033d80f4b", 4), ("2", "02d50d62d9c04c839e5d", 3)
        ):
            continue
        grouped = w["run"] == "3"
        target = 4339409859939438 if grouped else 1
        modes = {k: (fixed, groups) for k, fixed, groups in policies(w)}
        fixed, groups = modes["grouped" if grouped else "independent"]
        masks = [fixed]
        for group in groups:
            masks += [m | group for m in masks]
        names = {}
        for _, row in w["events"]:
            for name in row:
                if name not in names:
                    names[name] = len(names) + 1
        by_mask = {}
        for mask in masks:
            scores = defaultdict(Fraction)
            recent = {}
            for j, (width, row) in enumerate(w["events"]):
                if not mask & (1 << j):
                    continue
                for pos, name in enumerate(row):
                    scores[name] += Fraction(1, width)
                    recent[name] = (j, -pos)
            order = sorted(scores, key=lambda a: (scores[a], recent[a]), reverse=True)
            by_mask[mask] = dict(rank=order.index(target) + 1 if target in order else None,
                                 top=[names[p] for p in order[:3]], scores=[str(scores[p]) for p in order[:3]])
        if grouped:
            assert fixed == 8 and groups == [3, 4]
            assert by_mask[15]["rank"] == 4 and by_mask[11]["rank"] == 2 and by_mask[12]["rank"] is None
            assert by_mask[11]["top"] == [5, 4, 10] and by_mask[11]["scores"][:2] == ["13/36"] * 2
            assert [names[p] for p in w["events"][2][1]] == [9, 8]
        else:
            assert by_mask[7]["rank"] == 3 and by_mask[5]["rank"] == 2
        found[w["run"]] = {str(m): v for m, v in by_mask.items()}
    assert len(found) == 2
    return found


def evidence(tex):
    def printed(*literals):
        assert all(value in tex for value in literals), literals

    service = read("service/verification.json")
    assert [service["catalog"][s] for s in ("session", "window", "mention")] == [308, 1373, 5958]
    assert service["sqlite_bytes"] == 765952 and service["browser"]["script_errors"] == 0
    assert [service["oracle"][s] for s in (
        "exact_sql_mask_orders", "named_http_queries_against_exhaustive_masks", "positive_second_witnesses",
        "unattainable_known_targets", "unknown_file_queries")] == [24, 93, 14, 79, 5]
    printed("308 sessions", "1,373 windows", "5,958 mentions", "765,952 bytes", "93 targets (14 positive, 79 negative)")

    point = read("position/witnesses.json.gz")
    assert len(point) == 2259 and sum(len(r["targets"]) for r in point) == 20251
    assert sum(r["masks"] for r in point) == 167444
    totals = read("bitmap/audit.json")["totals"]
    assert [totals[k] for k in ("worlds", "second_exists", "addresses", "reachable")] == [167444, 166948, 30071, 5595]
    printed("2,259 window--policy", "20,251 file", "167,444 policy--window worlds", "166,948 had", "30,071 file")

    raw = read("position/raw-timing.json.gz")
    point_summary = read("position/timing-summary.json")
    for mode, label in [("gray", "Incremental Gray code"), ("anchored", "Latest mention and leader"),
                        ("forced", "Same, with group fixing"), ("z3", "General solver (Z3)")]:
        records = [r for r in raw if r["method"] == mode]
        groups = defaultdict(list)
        for record in records:
            groups[record["key"]].append(record)
        assert len(groups) == 53 and all(len(rows) == 5 for rows in groups.values())
        times = [median(r["total"] for r in rows) / 1000 for rows in groups.values()]
        q = point_summary["all/" + mode]
        assert q["reachable"] == 14 and q["unknown"] == 0
        assert all(abs(a - b) < .006 for a, b in zip(q["total_us"], (median(times), quantile(times, .95))))
        printed(f"{label} & {q['total_us'][0]:,.1f} & {q['total_us'][1]:,.1f}")
        if mode != "z3":
            visits = sum(rows[0]["stats"].get("worlds", 0) for rows in groups.values())
            assert q["remaining_masks"] == visits
            printed(f"{visits:,}")

    compiled = read("bitmap/raw.json.gz")
    for band, n in [("2-4", 15), ("5-8", 13), ("9-15", 4)]:
        row = re.search(re.escape(band.replace("-", "--")) + r" & " + str(n) + r" & ([\d., &]+)\\", tex)
        assert row
        values = [float(v.replace(",", "")) for v in row.group(1).split("&")]
        for (mode, printed_time) in zip(("sort", "gray", "cohort", "bit_slices"), values):
            samples = defaultdict(list)
            for record in compiled:
                if record["band"] == band and record["method"] == mode:
                    samples[record["key"]].append(record["build_ns"] / 1000)
            assert len(samples) == n and all(len(v) == 5 for v in samples.values())
            assert abs(printed_time - median(median(v) for v in samples.values())) <= .050001

    ext = read("bitmap_external/results.json")["rows"]
    short = [r for r in ext if r["family"] in {"moatless", "codestory"} and r["g"] <= 8]
    long = [r for r in ext if r["family"] in {"moatless", "codestory"} and r["g"] > 8]
    assert len(short) == 13 and all(r["scalar_over_bits"] < 1 for r in short)
    assert len(long) == 4 and all(r["family"] == "moatless" and r["g"] in (9,10) for r in long)
    assert sum(r["scalar_over_bits"] > 1 for r in long) == 3
    assert round(median(r["scalar_over_bits"] for r in long), 3) == 1.247
    separate = read("bitmap_external/results.json")["by_band"]["moatless/9–12"]
    printed("three of the four", "1.247", "thirteen shorter",
            f"{separate['bit_ms']:.3f} and {separate['scalar_ms']:.3f} ms")

    explanation = read("explain/per-file.json.gz")
    changes, locks = [], []
    example_found = False
    for panel in explanation:
        current = (1 << len(panel["groups"])) - 1
        for file, first, nearest, pin, greedy, count in panel["files"]:
            changes.append(((current ^ first).bit_count(), (current ^ nearest).bit_count()))
            locks.append((pin.bit_count(), greedy.bit_count()))
            if (panel["session"], panel["stop"], file) == ("05c022e2bc903633c081", 16, 40):
                assert count == 7104 and locks[-1] == (4, 14)
                example_found = True
    assert example_found and len(changes) == 3434 and sum(a > b for a,b in changes) == 2127
    screen = read("explain/interface-verification.json")
    assert [screen[k] for k in ("full_window_witnesses", "default_nearest_edits", "default_reference_edits",
                               "default_minimum_locks", "default_greedy_locks")] == [7104, 1, 10, 4, 14]
    assert sum(a == 1 for a,_ in locks) == 2789 and sum(a < b for a,b in locks) == 131
    assert [round(sum(v) / len(v), 2) for v in zip(*changes)] == [3.81, 2.33]
    printed("7,104", "3,434 file", "3.81 group", "2.33", "2,127", "2,789", "131 cases")
    assert read("prior/matching.json")["grouped"]["worlds"] == 12576
    assert read("prior/width-two.json")["queries"] == 18996
    return example()


def verify(render):
    tex = (HERE / "paper.tex").read_text("utf8")
    examples = evidence(tex)
    with Image.open(ROUND / "service/service-desktop.png") as screen, Image.open(HERE / "interface.png") as figure:
        assert ImageChops.difference(screen.convert("RGB").crop(CROP), figure).getbbox() is None

    directory = HERE / ".preview"
    if render:
        directory.mkdir(exist_ok=True)
    links, pages = set(), []
    with pymupdf.open(HERE / "paper.pdf") as document:
        assert len(document) == 4 and document.metadata["author"] == "Working draft, authorship pending"
        for i, page in enumerate(document, 1):
            words = page.get_text("words")
            assert 370 < len(words) < 1200 and list(page.rect) == [0, 0, 612, 792]
            assert all(w[0] > 45 and w[2] < 567 and w[1] > 30 and w[3] < 733 for w in words)
            assert len(page.get_images()) == int(i == 2)
            links.update(a["uri"] for a in page.get_links() if a.get("uri"))
            raster = page.get_pixmap(matrix=pymupdf.Matrix(1.4,1.4), alpha=False)
            if render:
                raster.save(directory / f"page-{i}.png")
            pages.append(dict(words=len(words), bottom=round(max(w[3] for w in words),1), raster=digest(raster.samples)))
    assert links == set(re.findall(r"\\href\{(https://[^}]+)\}", tex)) and len(links) >= 12
    if (HERE / "paper.log").is_file():
        log = (HERE / "paper.log").read_text("utf8", errors="replace")
        assert "Overfull" not in log and "undefined references" not in log
    return {"pdf_sha256": digest((HERE / "paper.pdf").read_bytes()),
            "pages": pages, "outgoing": sorted(links), "witnesses": examples,
            "input_sha256": {name: digest((ROUND / name).read_bytes()) for name in INPUTS}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--render", action="store_true")
    args = cli.parse_args()
    output = verify(args.render)
    receipt = HERE / "verification.json"
    if args.verify:
        assert output == json.loads(receipt.read_bytes())
    else:
        receipt.write_text(json.dumps(output, sort_keys=True, indent=2) + "\n", "utf8", newline="\n")
    print(output["pdf_sha256"], output["pages"])

