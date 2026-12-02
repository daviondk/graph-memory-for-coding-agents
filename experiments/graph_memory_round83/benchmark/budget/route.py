"""Batch routing. This program only opens the local request bank and a 125-row training bank."""
from itertools import combinations

from budget_io import HERE, common, read, store

PARAMS = ("half", "zero", "one")
SEALED = ("PROTOCOL_RU.md", "sources.json", "budget_io.py", "prepare.py", "route.py",
          "requests.json.gz", "dev_gain.json.gz", "calibration.json", "routes.json.gz")


def urgency(row):
    orders = [row[name] for name in ("Flat", "Exhaustive", "Stella")]
    sets = [set(order[:3]) for order in orders]
    disagreement = 10 * sum(3 - len(a & b) for a, b in combinations(sets, 2))
    def rank(order, item):
        return order.index(item) + 1 if item in order else 6
    third, fourth = row["open"][2:]
    boundary = 3 * (15 - sum(rank(o, fourth) - rank(o, third) for o in orders))
    return {"half": disagreement + boundary, "zero": 2 * disagreement, "one": 2 * boundary,
            "Single": 3 - len(sets[1] & sets[2]), "QuotaHash": 0}


def route():
    bank = read("requests.json.gz")
    gains = {int(i): v for i, v in read("dev_gain.json.gz").items()}
    assert set(gains) == set(bank["batches"]["answerable"]["dev"])
    ties = {r["id"]: r["tie"] for r in bank["local"]}
    score = {r["id"]: urgency(r) for r in bank["local"]}
    def assigned(ids, method, quarters):
        return sorted(ids, key=lambda i: (-score[i][method], ties[i]))[:len(ids)*quarters//4]
    dev = bank["batches"]["answerable"]["dev"]
    train = {p: sum(gains[i] for i in assigned(dev, p, 2)) for p in PARAMS}
    chosen = max(PARAMS, key=lambda p: train[p])
    routes = {}
    for panel, batches in bank["batches"].items():
        routes[panel] = {}
        for part, ids in batches.items():
            routes[panel][part] = {str(q): {name: sorted(assigned(ids, method, q))
                                            for name, method in (("Agreement", chosen), ("Single", "Single"),
                                                                 ("QuotaHash", "QuotaHash"))}
                                   for q in (1, 2, 3)}
    return {"lambda": chosen, "dev_gain_against_open": train, "training_n": len(dev)}, routes


def check_seal():
    assert read("seal.json") == {name: common.filehash(HERE / name) for name in SEALED}


if __name__ == "__main__":
    args = common.arguments()
    calibration, routes = route()
    store("calibration.json", calibration, args.verify)
    store("routes.json.gz", routes, args.verify)
    store("seal.json", {name: common.filehash(HERE / name) for name in SEALED}, args.verify)
    check_seal()
    print("Batched selections reproduced; development-only calibration:", calibration)

