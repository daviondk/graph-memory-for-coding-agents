"""Replay a path-evidence display rule using frozen model and tokenizer receipts."""
import argparse
import gzip
import hashlib
import json
import random
from collections import Counter, defaultdict
from math import comb
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
EVIDENCE = HERE.parent / "reader_evidence"
PLAIN = EXP / "graph_memory_round65" / "reader"
GOLD = EXP / "graph_memory_round64" / "external" / "article-labels.json.gz"
POLICIES = ("gated_real", "always_real", "always_plain", "gated_masked")
SEED = 660332


def read(path):
    payload = path.read_bytes()
    if path.suffix == ".gz":
        payload = gzip.decompress(payload)
    return json.loads(payload)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified(directory):
    seal = read(directory / "seal.json")
    for key, name in (("packs", "packs.json"), ("answers", "answers.jsonl"), ("hardware", "hardware.json")):
        assert sha(directory / name) == seal[key], name
    answers = [json.loads(line) for line in (directory / "answers.jsonl").read_bytes().splitlines()]
    return read(directory / "packs.json"), answers


def decisions():
    ep, new_answers = verified(EVIDENCE)
    pp, old_answers = verified(PLAIN)
    cards = read(EVIDENCE / "cards.json.gz")
    assert ep["cards_sha256"] == sha(EVIDENCE / "cards.json.gz")
    assert ep["model"] == pp["model"] and ep["server"] == pp["server"] and ep["params"] == pp["params"]
    assert [a["id"] for a in new_answers] == ep["order"]
    real = {a["id"]: a for a in new_answers}
    old = {a["pack"]: a for a in old_answers}
    assert len(real) == len(new_answers) and len(old) == len(old_answers)
    assert set(pp["issues"]) == set(ep["cases"]) == set(cards) and len(cards) == 87
    rows = []
    for q, card in sorted(cards.items()):
        paths = card["paths"]
        flags = card["fields"]
        gate = len({tuple(v) for v in flags}) > 1
        assert len(paths) == len(set(paths)) == len(flags) == 5
        case = ep["cases"][q]
        prior = pp["issues"][q]
        assert case["common_sha256"] == prior["common_sha256"]
        direct_history = prior["modes"]["direct_history"]
        assert paths == direct_history["paths"]
        assert case["plain_pack"] == direct_history["pack"] == card["prior_pack"]
        baseline = old[case["plain_pack"]]
        assert baseline["prompt_sha256"] == pp["packs"][case["plain_pack"]]["token_sha256"] == case["plain_token_sha256"]
        assert baseline["n_input"] == case["plain_n_input"]
        arms = {"plain": baseline}
        for mode in ("real", "masked"):
            key = case["modes"][mode]
            answer = real[key]
            assert ep["packs"][key]["q"] == q
            assert answer["n_input"] == ep["packs"][key]["n_input"] == case["tokens_per_new_arm"]
            arms[mode] = answer
        used = ("real" if gate else "plain", "real", "plain", "masked" if gate else "plain")
        outputs = {}
        for policy, mode in zip(POLICIES, used):
            answer = arms[mode]
            digit = answer["digit"]
            assert digit is None or digit in (1, 2, 3, 4, 5)
            prompt = case["plain_token_sha256"] if mode == "plain" else case["modes"][mode]
            outputs[policy] = {"mode": mode, "prompt_sha256": prompt, "n_input": answer["n_input"],
                               "path": None if digit is None else paths[digit-1]}
        rows.append({"issue": q, "project": card["project"], "gate": gate, "paths": paths, "outputs": outputs})
    assert sum(r["gate"] for r in rows) == 28
    return rows


def summarize(rows):
    counts = {}
    for p in POLICIES:
        outputs = [r["outputs"][p] for r in rows]
        cards = sum(o["mode"] != "plain" for o in outputs)
        counts[p] = {"hits": sum(o["hit"] for o in outputs), "queries": len(rows),
                     "hit_at_1": mean(o["hit"] for o in outputs), "input_tokens": sum(o["n_input"] for o in outputs),
                     "queries_with_cards": cards, "card_rows": 5 * cards,
                     "unique_prompt_hashes": len({o["prompt_sha256"] for o in outputs})}
    contrasts = {}
    for comp in POLICIES[1:]:
        delta = []
        changed = 0
        for r in rows:
            a = r["outputs"]["gated_real"]
            b = r["outputs"][comp]
            delta.append(a["hit"] - b["hit"])
            changed += int(a["path"] != b["path"])
        w, losses = delta.count(1), delta.count(-1)
        n = w + losses
        p = min(1., 2 * sum(comb(n,k) for k in range(min(w,losses)+1)) / 2**n)
        by_project = defaultdict(list)
        for row, d in zip(rows, delta):
            by_project[row["project"]].append(d)
        projects = sorted(by_project)
        sums = Counter({p:sum(by_project[p]) for p in projects})
        sizes = Counter({p:len(by_project[p]) for p in projects})
        rng = random.Random(SEED)
        draw = []
        for _ in range(10000):
            sample = rng.choices(projects, k=len(projects))
            draw.append(sum(sums[x] for x in sample) / sum(sizes[x] for x in sample))
        draw.sort()
        def quantile(q):
            ix = q * (len(draw)-1)
            lo = int(ix)
            return draw[lo] + (ix-lo) * (draw[lo+1] - draw[lo])
        ref = counts[comp]["input_tokens"]
        saved = ref - counts["gated_real"]["input_tokens"]
        contrasts[comp] = {"wins": w, "losses": losses, "hit_ties": len(rows)-n,
                           "path_changes": changed, "path_agreement": (len(rows)-changed)/len(rows),
                           "delta_hit": mean(delta), "equal_project_delta_hit": mean(map(mean,by_project.values())),
                           "cluster_ci95": [quantile(.025),quantile(.975)], "sign_p": p,
                           "tokens_saved": saved, "relative_saved": saved/ref}
    return {"n": len(rows), "oracle": sum(r["covered"] for r in rows), "policies": counts, "gated_real_vs": contrasts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="compare regenerated result files to frozen bytes")
    args = parser.parse_args()
    rows = decisions()
    gold = read(GOLD)["rows"]
    for row in rows:
        relevant = set(gold[row["issue"]])
        row["covered"] = bool(relevant.intersection(row["paths"]))
        for result in row["outputs"].values():
            result["hit"] = int(result["path"] in relevant)
    groups = {"all": rows, "gate_on": [r for r in rows if r["gate"]], "gate_off": [r for r in rows if not r["gate"]]}
    report = {"seed": SEED, "bootstrap": 10000, "hashes": {
        "new_answers": sha(EVIDENCE/"answers.jsonl"), "old_answers": sha(PLAIN/"answers.jsonl"),
        "cards": sha(EVIDENCE/"cards.json.gz"), "official_labels": sha(GOLD)},
        "groups": {name: summarize(group) for name,group in groups.items()}}
    for name,payload in (("per_task.json",rows),("results.json",report)):
        data = (json.dumps(payload,ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode()
        target = HERE/name
        if args.verify:
            assert target.read_bytes() == data, name
        else:
            target.write_bytes(data)
    print(json.dumps(report["groups"]["all"], ensure_ascii=True))


if __name__ == "__main__":
    main()
