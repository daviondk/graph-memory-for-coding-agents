"""Independent evaluator-side projection of evidence and positive-text components."""
import json
from collections import defaultdict

from common import arguments, digest, load_source, read, store
from predict import check_seal


def norm(s):
    return " ".join(s.casefold().split())


def project(data, pred):
    links, owners = list(range(len(data))), {}
    def root(i):
        while links[i] != i:
            links[i] = links[links[i]]
            i = links[i]
        return i
    def connect(i, key):
        previous = owners.setdefault(key, i)
        links[root(i)] = root(previous)
    rows, question_keys = [], []
    for i, (src, forecast) in enumerate(zip(data, pred, strict=True)):
        query = src["question"]
        assert forecast["row"] == i and forecast["query_sha256"] == digest(query)
        question_keys.append(digest(norm(query)))
        qid = src["question_id"]
        connect(i, ("id", qid.removesuffix("_abs")))
        ids = src["haystack_session_ids"]
        canon = {}
        for j, sid in enumerate(ids):
            canon.setdefault(sid, j)
        declared, positive_user = set(src["answer_session_ids"]), set()
        for sid, turns in zip(ids, src["haystack_sessions"], strict=True):
            if sid in declared:
                normalized = [[norm(t["role"]), norm(t["content"])] for t in turns]
                connect(i, ("session", digest(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")))))
            positive = [t for t in turns if t["role"] == "user" and t.get("has_answer", False)]
            if positive:
                for t in positive:
                    connect(i, ("turn", digest(norm(t["content"]))))
                if "answer" in sid:
                    positive_user.add(sid)
        rows.append({"row": i, "abs": qid.endswith("_abs"), "type": src["question_type"],
                     "declared": sorted(canon[s] for s in declared),
                     "user": sorted(canon[s] for s in positive_user)})
    groups = defaultdict(list)
    for i in range(len(rows)):
        groups[root(i)].append(i)
    for indices in groups.values():
        key = min(question_keys[i] for i in indices)
        partition = "dev" if int(digest("830720|" + key), 16) % 4 == 0 else "test"
        for i in indices:
            rows[i]["component"] = key
            rows[i]["split"] = partition
    assert sum(not r["abs"] and bool(r["declared"]) for r in rows) == 470
    assert sum(not r["abs"] and bool(r["user"]) for r in rows) == 419
    assert sum(r["abs"] for r in rows) == 30
    return rows


if __name__ == "__main__":
    args = arguments(sources=True)
    check_seal()
    result = project(load_source(args.data, "longmemeval_s_cleaned.json"), read("predictions.json.gz"))
    store("labels.json.gz", result, args.verify)
    print("Validated 500 official question labels and component assignments")

