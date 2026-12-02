"""Reconcile historical PR identities on sealed path projections, without current labels."""
import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from math import lcm
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round74"
INPUTS = ("fusion/cards.json", "fusion/predictions.json", "official/predictions.json.gz",
          "official/history-ledger.json.gz", "retention/feedback.json.gz", "holdout/feedback.json.gz")
METHODS = ("prior_files", "action_receipt", "raw_bm25", "echo_capped")
MATCHED = ("Fill", "Vote", "PRVote", "CardRRF", "CardPR", "History", "JointSum", "JointPR")
CONTROLS = ("four_card_fill", "mix_fifo")
ALLOW = {"submitted", "no-production", "unsubmitted"}
UNIT = lcm(61, 62, 63)


def hashed(text):
    return sha256(text.encode("utf-8")).hexdigest()[:16]


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def persist(name, data, verify):
    path = HERE / name
    raw = (json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if verify:
        assert (gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()) == raw, name
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)


def fuse(pool, evidence):
    scores = {name: {} for name in MATCHED}
    for path in pool:
        cards, changes = evidence[path]
        weights = [UNIT // (60 + rank) for method, sid, rank in cards]
        card_max = {}
        for (_, sid, _), weight in zip(cards, weights, strict=True):
            card_max[sid] = max(weight, card_max.get(sid, 0))
        joint_max = card_max.copy()
        for sid in changes:
            joint_max[sid] = max(UNIT // 61, joint_max.get(sid, 0))
        values = (0, len(cards), len(card_max), sum(weights), sum(card_max.values()), len(changes),
                  sum(weights) + len(changes) * (UNIT // 61), sum(joint_max.values()))
        for name, value in zip(MATCHED, values, strict=True):
            scores[name][path] = value
    return {m: sorted(pool, key=lambda p: -values[p])[:3] for m, values in scores.items()}


def history(inputs):
    ledger = {sid: (repo, status) for repo, sid, status in inputs["official/history-ledger.json.gz"]["rows"]}
    feedback = inputs["retention/feedback.json.gz"] + inputs["holdout/feedback.json.gz"]
    prior = defaultdict(list)
    links = set()
    seen = set()
    for sid, paths, _ in feedback:
        repo, status = ledger[sid]
        assert status in ALLOW and sid not in seen and len(set(paths)) == len(paths)
        seen.add(sid)
        assert not paths or status == "submitted"
        alias = hashed(sid)
        links.update((alias, path) for path in paths)
        prior[repo].append((int(sid.rsplit("-", 1)[1]), alias, paths))
    assert len(ledger) == 2449 and len(seen) == 2399
    assert seen == {sid for sid, (_, status) in ledger.items() if status in ALLOW}
    return ledger, prior, len(links)


def row_for(card_row, target, frozen_fill, ledger, past):
    iid, repo = card_row["id"], card_row["repo"]
    newer = int(iid.rsplit("-", 1)[1])
    assert repo == target["repo"] and target["id"] == iid
    prior = defaultdict(set)
    for number, sid, paths in past:
        if number < newer:
            for path in paths:
                prior[path].add(sid)
    assert set(prior) == set(target["pool"])
    accepted = target["status"] == "ok"
    pool, cards = [], defaultdict(list)
    counts = Counter()
    for method in METHODS:
        card = card_row["cards"][method]
        sid, paths = card["session"], card["paths"]
        assert len(paths) == len(set(paths)) <= 3
        assert sid.rsplit("-", 1)[0].replace("__", "/").lower() == repo.lower()
        assert int(sid.rsplit("-", 1)[1]) < newer
        if not accepted or sid not in ledger or ledger[sid] not in {(repo, s) for s in ALLOW}:
            counts["excluded_cards"] += 1
            continue
        counts["eligible_cards"] += 1
        for rank, name in enumerate(paths, 1):
            path = hashed(name)
            if path not in cards:
                pool.append(path)
            cards[path].append([method, hashed(sid), rank])
    evidence = {p: [cards[p], sorted(prior[p])] for p in pool}
    for path, (obs, changed) in evidence.items():
        sources = {sid for _, sid, _ in obs}
        together = sources.union(changed)
        counts["candidates"] += 1
        counts["card_positions"] += len(obs)
        counts["card_distinct_links"] += len(sources)
        counts["history_links"] += len(changed)
        counts["cross_view_overlap"] += len(sources.intersection(changed))
        counts["distinct_joint_links"] += len(together)
        counts["card_repeat_candidates"] += len(obs) > len(sources)
        counts["joint_repeat_candidates"] += len(obs) + len(changed) > len(together)
        counts["multisource_card_candidates"] += len(sources) >= 2
        counts["multisource_joint_candidates"] += len(together) >= 2
        counts["new_multisource_candidates"] += len(sources) < 2 <= len(together)
        counts["new_source_candidates"] += bool(set(changed) - sources)
    arms = fuse(pool, evidence)
    assert all(len(v) == len(set(v)) == min(3, len(pool)) and set(v) <= set(pool) for v in arms.values())
    arms["mix_fifo"] = target["arms"]["mix_fifo"]
    arms["four_card_fill"] = [hashed(p) for p in frozen_fill]
    return {"id": hashed(iid), "repo": hashed(repo), "accepted": accepted,
            "pool": pool, "evidence": evidence, "cost": dict(counts), "arms": arms,
            "mix_fifo_source_cost": target["cost"]["mix_fifo"]}


def run(verify):
    inputs = {path: read(OLD / path) for path in INPUTS}
    targets = {v["id"]: v for v in inputs["official/predictions.json.gz"]["rows"]}
    base = {r["id"]: r["arms"]["fill"] for r in inputs["fusion/predictions.json"]}
    ledger, prior, links = history(inputs)
    cards = inputs["fusion/cards.json"]
    assert len(cards) == len(targets) == 111 and set(targets).isdisjoint(ledger)
    rows = [row_for(r, targets[r["id"]], base[r["id"]], ledger, prior[r["repo"]]) for r in cards]
    assert len({r["id"] for r in rows}) == 111 and len({r["repo"] for r in rows}) == 90
    data = {"rows": rows, "prior_prs": sum(map(len, prior.values())), "prior_path_links": links,
            "inputs_bytes": {p: (OLD / p).stat().st_size for p in INPUTS}}
    persist("predictions.json.gz", data, verify)
    hashed_files = {p: sha256((OLD / p).read_bytes()).hexdigest() for p in INPUTS}
    for p in ("predict.py", "PROTOCOL_RU.md", "predictions.json.gz"):
        hashed_files[p] = sha256((HERE / p).read_bytes()).hexdigest()
    persist("seal.json", {"inputs_and_prediction_sha256": hashed_files, "tasks": len(rows)}, verify)
    print("Sealed", len(rows), "assignments,", sum(len(r["pool"]) for r in rows), "candidate paths.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    run(cli.parse_args().verify)
