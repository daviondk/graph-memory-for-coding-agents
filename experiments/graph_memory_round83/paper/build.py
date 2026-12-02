"""Rebuild the IEEE draft and independently check printed claims against the artifacts."""
import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import fitz
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
CROP = (131, 499, 1111, 917)


def verify(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(name):
    path = ROUND / name
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def uleb_list(words):
    blob = bytearray()
    for word in words:
        while word >= 128:
            blob.append(128 + (word & 127))
            word >>= 7
        blob.append(word)
    return bytes(blob)


def decode_list(blob):
    result = []
    shift = value = 0
    for byte in blob:
        value |= (byte & 127) << shift
        if byte & 128:
            shift += 7
        else:
            result.append(value)
            shift = value = 0
    verify(not shift, "incomplete ULEB128 word")
    return result


def check_native():
    sys.path.insert(0, str(ROUND / "provenance"))
    from cursor_reads import sessions
    released = read("codec/native-full.json")
    for panel, expected in (("CursorRead1", (687, 1023, 20)), ("CursorRead2", (796, 1075, 20))):
        source_count = query_count = peak = 0
        for _, _, _, records in sessions(panel):
            for record in records:
                code = uleb_list(record.paths)
                peak = max(peak, len(code))
                verify(len(code) <= 26, "complete native source exceeds actual budget")
                source_count += 1
                for _, q in record.queries:
                    resident = decode_list(code)
                    answer = resident if q in resident else []
                    verify(answer == (list(record.paths) if q in record.paths else []), "local native order")
                    query_count += 1
        verify((source_count, query_count, peak) == expected, "native totals and peak")
        verify(released[panel]["sqlite_connections"] == 0 and released[panel]["max_actual_bytes"] == peak
               and released[panel]["exact_answers"] == query_count, "released native control")


def claims():
    panel = read("codec/results.json")["panels"]["CursorRead1"]
    stats = panel["fixed4"]["totals"]
    tasks = read("codec/task-counts.json.gz")["CursorRead1"]["fixed4"]
    methods = ["Xor", "TrainedLiteral"]
    metrics = {"requests": [1023, 1023], "returned_bytes": [9906, 10079],
               "sql": [359, 359], "native_returned_bytes": [1551, 1544],
               "client_bytes": [7082, 7082], "postings": [1852, 1607],
               "ordinal_write_bytes": [245, 0], "width5_returned_bytes": [37, 210]}
    for name, expected in metrics.items():
        verify([stats[method].get(name, 0) for method in methods] == expected, name)
        verify([sum(row[method].get(name, 0) for row in tasks.values())
                for method in methods] == expected, "raw tasks: " + name)
    verify(panel["widths"]["5"] == {"sources": 49, "requests": 85, "hits": 37}, "width five")
    timings = read("codec/position_scan/results.json")["panels"]["CursorRead1"]
    verify(timings["tasks_with_queries"] == 25 and timings["methods"]["Scan"]["requests"] == 85, "timed subset")
    for mode, expected in (("whole", [38.32, 43.15]), ("read", [12.57, 3.97])):
        verify([round(timings[mode]["task_mean_us"][plan], 2) for plan in ("Scan", "Index")] == expected,
               "measured scan and index cost")
    verify(245 * 15 == stats["Xor"]["posting_key_bytes"] - stats["TrainedLiteral"]["posting_key_bytes"],
           "additional logical posting key bytes")
    diffs = [(tasks[t]["Xor"].get("returned_bytes", 0) - tasks[t]["TrainedLiteral"].get("returned_bytes", 0)) /
             tasks[t]["Xor"]["requests"] for t in sorted(tasks)]
    verify(len(diffs) == 57, "task count")
    ci = np.quantile(np.random.default_rng(830506).choice(diffs, (10000, 57)).mean(axis=1), [.025, .975])
    verify([round(float(x), 3) for x in (np.mean(diffs), *ci)] == [-.252, -.424, -.108], "task uncertainty")
    cert = read("codec_theory/results.json")["certificates"]["exact_small"][4]
    universe = 2 ** 52
    positives = 5 * (universe - 1) * (universe - 2) * (universe - 3) * (universe - 4)
    verify(cert["cache_bits"] == 208 and cert["positive_bits"] == 3 and
           int(cert["positives_per_query"]) == positives and 2 ** 210 < positives <= 2 ** 211, "three-bit bound")
    sys.path.insert(0, str(ROUND / "exhibit"))
    from engine import scenario
    for key, step, path, sizes in (("retained", 96, 32, [1, 7, 33]), ("omitted", 103, 8, [1, 0, 33]),
                                   ("miss", 112, 33, [0, 0, 0])):
        state = scenario(key)
        verify(state["session"] == "81ea4630c7ee6cf51d8c" and state["source"] == 12, "fixture")
        verify((state["step"], state["path"]) == (step, path) and
               [r["payload_bytes"] for r in state["plans"]] == sizes, "real SQL result")
        verify(len(set(tuple(r["answer"]) for r in state["plans"])) == 1, "same caller-visible order")
    check_native()


def pdf_checks(path):
    with fitz.open(path) as doc:
        verify(2 <= len(doc) <= 3, "two- or three-page demonstration")
        for page in doc:
            verify(tuple(page.rect) == (0, 0, 612, 792), "US Letter")
            verify(all(page.rect.contains(fitz.Rect(w[:4])) for w in page.get_text("words")), "content bounds")
            verify(all(doc.extract_font(f[0])[3] for f in page.get_fonts()), "embedded fonts")
            verify(len(page.get_text().split()) >= 100, "sparsely populated page")
        text = unicodedata.normalize("NFKC", " ".join(page.get_text() for page in doc))
        for term in ("9,906", "10,079", "1,023", "359", "1,551", "1,544", "1,075", "7,082", "245",
                     "0.252", "0.424", "0.108", "3,675", "38.32", "43.15", "12.57", "3.97",
                     "20 bytes", "OpenAI Codex", "ACKNOWLEDGMENTS", "REFERENCES"):
            verify(term in text, "missing printed claim: " + term)
        verify("??" not in text and "\ufffd" not in text, "incomplete references")
        for name in ("graph_memory_round83/exhibit", "graph_memory_round83/codec_theory", "graph_memory_round83/codec",
                     "1504.00553", "10.3390/e26040338", "sqlite.org/queryplanner"):
            verify(any(name in link.get("uri", "") for p in doc for link in p.get_links()), "missing reference: " + name)
        verify(any(im[2:4] == (CROP[2] - CROP[0], CROP[3] - CROP[1])
                   for page in doc for im in page.get_images()), "browser crop")
    print("Verified printed claims, independent task sums and bootstrap, native cache, SQL probes, PDF and links.")


def build():
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        work = Path(name)
        shutil.copyfile(HERE / "paper.tex", work / "paper.tex")
        with Image.open(ROUND / "exhibit" / "omitted.webp") as screenshot:
            verify(screenshot.size == (1240, 960), "archived browser size")
            screenshot.crop(CROP).save(work / "query.png")
        subprocess.run(["tectonic", "--only-cached", "paper.tex"], cwd=work, check=True,
                       env=dict(os.environ, SOURCE_DATE_EPOCH="1"))
        pdf_checks(work / "paper.pdf")
        shutil.copyfile(work / "paper.pdf", HERE / "paper.pdf")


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
