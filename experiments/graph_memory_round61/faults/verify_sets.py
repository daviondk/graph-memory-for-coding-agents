"""Exhaust all assignments of six IDs to absent/resident/exception/both/genuinely lost."""
from collections import Counter
from itertools import product
from pathlib import Path
import json
from fault_reader import WIDTH, pack, reconcile, split, update


def test():
    # Both single-byte and multi-byte varints, both parities, zero and noncontiguous IDs.
    universe = (0, 1, 126, 129, 300, 641)
    checks = Counter()
    for states in product(range(5), repeat=len(universe)):
        actual = tuple(j for j, state in zip(universe, states) if state)
        resident = {j for j, state in zip(universe, states) if state in (1, 3)}
        exceptions = {j for j, state in zip(universe, states) if state in (2, 3)}
        missing = {j for j, state in zip(universe, states) if state == 4}
        for width in sorted(set(WIDTH.values())):
            fields = [0] * width
            for j in actual:
                update(fields, j)
            decoded, ex = split(pack(fields, exceptions), width)
            assert fields == decoded and set(ex) == exceptions
            ids, deficit = reconcile(decoded, resident.union(ex), 642)
            assert deficit == len(missing)
            possible = (not missing if width == 1 else len(missing) <= 1 if width == 2
                        else len(set(j % 2 for j in missing)) == len(missing))
            assert ids == (actual if possible else None)
            checks[f"width_{width}/" + ("decoded" if possible else "fallback")] += 1
    # Loss of a source append with no resident evidence for the new member violates the invariant.
    fields = [0, 0]
    update(fields, 1)
    stale, _ = reconcile(fields, {1}, 4)
    assert stale == (1,) and stale != (1, 3)
    return dict(assignments=5**6, checks=dict(checks), stale_append=dict(
        actual=[1, 3], claimed=list(stale), reason="unreported source update invalidates subset cardinality witness"))


if __name__ == "__main__":
    result = test()
    path = Path(__file__).with_name("set-checks.json")
    if path.exists():
        assert json.loads(path.read_text()) == result
    else:
        path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(sum(result["checks"].values()), "set checks and stale-append counterexample")
