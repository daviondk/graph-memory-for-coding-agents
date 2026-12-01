"""Run one counterbalanced presentation using the frozen R65 reader and challenge."""
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parents[1] / "graph_memory_round65/reader"
sys.path.insert(0, str(ORIGINAL))
import reader as previous

old_plans = previous.plans
old_choices = previous.choices


def reverse_choices(q, ranks):
    cards = old_choices(q, ranks)
    for card in cards.values():
        paths = list(reversed(card["paths"]))
        card["paths"] = paths
        card["pack"] = previous.stable("r65-reader-pack-v1", q, *paths)
    return cards


def make_plans(ranks, obs, issues, excerpts):
    with patch.object(previous, "HERE", ORIGINAL):
        original, _ = old_plans(ranks, obs, issues, excerpts)
        assert original == previous.read(ORIGINAL / "packs.json")
        with patch.object(previous, "choices", reverse_choices):
            new, tokens = old_plans(ranks, obs, issues, excerpts)
    pairs = validate(original, new)
    new["order"] = [pairs[k] for k in original["order"]]
    new["original_to_reversed"] = pairs
    new["source_files"].update({
        "R66/" + name: previous.digest((HERE / name).read_bytes())
        for name in ("PROTOCOL_RU.md", "run.py")})
    return new, tokens


def validate(old, new):
    assert old["issues"].keys() == new["issues"].keys()
    assert len(old["issues"]) == 87
    assert all(old[k] == new[k] for k in ("params","server","model","common_template_sha256"))
    pairs = {}
    for q, before in old["issues"].items():
        after = new["issues"][q]
        assert {k:v for k,v in before.items() if k != "modes"} == {k:v for k,v in after.items() if k != "modes"}
        assert set(before["modes"]) == set(after["modes"]) == set(previous.ARMS)
        for arm, x in before["modes"].items():
            y = after["modes"][arm]
            assert x["paths"][::-1] == y["paths"] and len(set(y["paths"])) == 5
            assert x["first"] == y["first"] and before["first_file"] not in y["paths"]
            assert pairs.setdefault(x["pack"], y["pack"]) == y["pack"]
            assert old["packs"][x["pack"]]["token_sha256"] != new["packs"][y["pack"]]["token_sha256"]
    assert len(pairs) == len(set(pairs.values())) == 166
    assert set(pairs)==set(old["packs"]) and set(pairs.values())==set(new["packs"])
    return pairs


if __name__ == "__main__":
    with patch.object(previous, "HERE", HERE), patch.object(previous, "plans", make_plans):
        previous.main()
