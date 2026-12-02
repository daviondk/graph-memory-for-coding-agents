"""Reconstruct each policy's available paths, storage bounds and coverage without model scores."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads(gzip.decompress((HERE / (name + ".json.gz")).read_bytes()))


def audit():
    archive = read("predictions")
    feedback = {task: (paths, n) for task, paths, n in read("feedback")}
    final = read("storage")
    modes = archive["modes"]
    assert modes == ["frequency", "last1", "fifo2", "diverse2", "archive"]
    occurrences = defaultdict(Counter)
    last = defaultdict(dict)
    previous_issue = {}
    n_prior = Counter()
    strata = defaultdict(Counter)
    checked = Counter()
    hashed = "0" * 64
    for row in archive["rows"]:
        repo, task, _, path_count, ranks, costs = row
        key = int(task.rsplit("-", 1)[-1])
        assert previous_issue.get(repo, -1) < key
        previous_issue[repo] = key
        data = json.dumps(row, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
        hashed = sha256(bytes.fromhex(hashed) + data).hexdigest()
        count = occurrences[repo]
        assert len(count) == path_count
        all_refs = count.total()
        cap2 = sum(min(n, 2) for n in count.values())
        assert [x[0] for x in costs] == [0, path_count, cap2, cap2, all_refs]
        for ranking in ranks:
            assert len(ranking) == len(set(ranking)) == min(3, path_count)
            assert all(p in count for p in ranking)
        # Lexical tie-breaking uses original paths; hashes need not preserve that order.
        expected = sorted(((n, last[repo][p]) for p, n in count.items()), reverse=True)[:3]
        assert [(count[p], last[repo][p]) for p in ranks[0]] == expected
        labels, known = feedback[task]
        assert len(set(labels)) == len(labels) and sum(p in count for p in labels) == known

        prev = n_prior[repo]
        group = "0" if prev == 0 else "1-2" if prev < 3 else "3-9" if prev < 10 else "10+"
        c = strata[group]
        c["queries"] += 1
        c["queries_with_observed_edits"] += bool(labels)
        c["queries_with_repeated_observed_path"] += bool(known)
        c["observed_path_instances"] += len(labels)
        c["available_path_instances"] += known
        for mode, ranking in zip(modes, ranks):
            c["hit3_" + mode] += bool(set(ranking).intersection(labels))
        checked["rank_lists"] += len(ranks)
        checked["returned_paths"] += sum(map(len, ranks))
        checked["storage_capacity_checks"] += len(costs)
        count.update(labels)
        last[repo].update({p: key for p in labels})
        n_prior[repo] += bool(labels)
    assert hashed == archive["chain"]
    for repo, cost in final.items():
        count = occurrences[repo]
        assert [x[0] for x in cost["policies"]] == [0, len(count), sum(min(v, 2) for v in count.values()),
                                                    sum(min(v, 2) for v in count.values()), count.total()]
    return {"verified": dict(checked), "chain": hashed, "strata_by_previous_nonempty_submissions": dict(strata)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    stats = audit()
    data = (json.dumps(stats, sort_keys=True, indent=2) + "\n").encode()
    file = HERE / "availability-audit.json"
    if args.verify:
        assert data == file.read_bytes()
    else:
        file.write_bytes(data)
    print(json.dumps(stats))
