"""Independent bounded archive implementation on generated streams and invariant over all forecasts."""
from random import Random
from forecast import HERE, EXTERNAL, FAMILIES, START, TOOLS, insert, read, store


def slow(history):
    survivors = {}
    for step in range(len(history)):
        live = set(x for _, fs in history[max(0, step-7):step+1] for x in fs)
        if step >= 8:
            typ, expired = history[step-8]
            for j, p in enumerate(expired):
                survivors[p] = (step, -j, typ)
        survivors = {p: v for p, v in survivors.items() if p not in live}
        ranked = sorted(survivors, key=survivors.get, reverse=True)
        survivors = {p: survivors[p] for p in ranked[:2]}
    return tuple((p, record[2]) for p, record in survivors.items())


def main():
    seed = Random(76019)
    state = START
    steps = 0
    for _ in range(100):
        hist = []
        state = START
        for pos in range(36):
            typ = seed.choice(("search", *TOOLS))
            fs = tuple(seed.sample(range(16), seed.randint(1, 5) if typ == "search" else 1))
            hist.append((typ, fs))
            state = insert(state, typ, fs)
            assert state[0] == tuple(hist[-8:]) and state[1] == slow(hist)
            steps += 1
    old = read(EXTERNAL / "predictions.json.gz")
    forecasts = read(HERE / "forecasts.json.gz")
    out = {}
    for family in FAMILIES:
        by_key = {(r["id"], r["section"], r["node"]): r for r in old[family]}
        for q, j, i, cold, r, e, refill, swap in forecasts[family]:
            hot = by_key[q,j,i]["orders"]["read"]["decay"]
            assert len(cold) <= 2 and refill[:len(hot)] == hot and len(refill) <= 3
            assert len(set(refill)) == len(refill) and all(len(set(o)) == len(o) <= 3 for o in (r,e,swap))
        out[family] = len(forecasts[family])
    store(HERE / "audit.json", dict(generated_states=steps, checked_prefixes=out))


if __name__ == "__main__":
    main()
