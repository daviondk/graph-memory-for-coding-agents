"""Count native search histories before window truncation or search-result deduplication."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R71 = EXP / "graph_memory_round71"
sys.path.insert(0, str(EXP / "graph_memory_round73/bitmap_external"))
from cohort_external import FILES, sequences


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def distribution(values):
    rows = list(values)
    return dict(n=len(rows), maximum=max(rows, default=0), at_least_17=sum(n >= 17 for n in rows),
                histogram=dict(sorted(Counter(rows).items())))


def inventory():
    panels, files = {}, set()
    for folder, field in (("external_content", "expanded"), ("next_read_external", "search"),
                          ("next_read_replication", "search")):
        path = R71 / folder / ("events.json.gz" if field == "expanded" else "episodes.json.gz")
        panels[folder] = distribution(len(row[field]) for row in read(path).values())
        files.add(path)
    path, roster = (R71 / "external" / name for name in ("events.json.gz", "roster.json.gz"))
    bank, ledger = read(path), read(roster)
    for run in (0, 1):
        ids = [sid for sid, row in ledger.items() if row["archive_run"] == run and row["status"] == "included"]
        panels["file_list_run_" + str(run)] = distribution(len(bank[sid]) for sid in ids)
    files.update((path, roster))
    for family, label, file in FILES:
        longest = []
        for source in read(file):
            largest = max((len(history) for _, _, history in sequences(source, family)), default=0)
            longest.append(largest)
        panels[family + "/" + label] = distribution(longest)
        files.add(file)
    return dict(panels=panels, sources={p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest()
                                       for p in sorted(files)})


if __name__ == "__main__":
    path = HERE / "native-lengths.json"
    payload = (json.dumps(inventory(), indent=2, sort_keys=True) + "\n").encode()
    if "--verify" in sys.argv:
        assert payload == path.read_bytes()
    else:
        path.write_bytes(payload)
