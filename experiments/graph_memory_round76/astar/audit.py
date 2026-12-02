"""Independent stress cases and committed-byte checks; timings are never rerun in verify mode."""
from collections import Counter
from hashlib import sha256
from random import Random
from study import HERE, MODES, R75, oracle, save, solve


def main():
    rng = Random(760722)
    stats = Counter()
    for _ in range(120):
        n = rng.randint(2, 7)
        events = []
        for i in range(n):
            num = rng.randint(1, 4)
            events.append((num, rng.sample(range(6), num)))
        fixed = 1 << (n - 1)
        groups = []
        for i in range(n - 1):
            t = rng.randrange(4)
            if t == 0:
                fixed |= 1 << i
            elif t == 1 and groups:
                groups[-1] |= 1 << i
            else:
                groups.append(1 << i)
        for target in sorted({p for _, ids in events for p in ids}):
            args = events, fixed, groups, target
            exact, proof = oracle(*args)
            for m in MODES:
                assert solve(*args, m) == exact
            stats["queries"] += 1
            stats["worlds"] += proof["worlds"]
            stats["tied_optima"] += proof["optimum_mask_ties"] > 1
            stats["changed_at_unit_cost"] += exact is not None and exact[-1] != proof["unit_optimum"][-1]
    save(HERE / "audit.json", stats)
    files = [HERE / name for name in ("PROTOCOL_RU.md", "engine.py", "study.py", "audit.py", "audit.json",
                                      "correctness.json.gz", "timings.json.gz", "results.json")]
    files += [R75 / "cold/roster.json.gz", R75 / "cold/plans.py", R75 / "rivals_cold/search.py"]
    root = HERE.parents[1]
    save(HERE / "digests.json", {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files})
    print(stats)


if __name__ == "__main__":
    main()
