"""Give the router local ranks, opaque cohort lists and past signed effects only."""
from budget_io import check_sources, common, store


def prepare(verify):
    check_sources()
    bank = common.read("blind.json.gz")
    labels = common.read("labels.json.gz")
    pred = common.read("predictions.json.gz")
    features, training = [], {}
    batches = {panel: {"dev": [], "test": []} for panel in ("answerable", "mixed")}
    for row, lab, forecast in zip(bank, labels, pred, strict=True):
        i = row["row"]
        assert i == lab["row"] == forecast["row"]
        features.append({"id": i, "tie": common.digest("831001|" + row["query_sha256"]),
                         "open": row["open"][:4], **{m: row["base"][m][:5]
                                                     for m in ("Flat", "Exhaustive", "Stella")}})
        batches["mixed"][lab["split"]].append(i)
        if lab["abs"]:
            continue
        batches["answerable"][lab["split"]].append(i)
        # Only the training partition supplies observed labels to calibration.
        if lab["split"] == "dev":
            gold = set(lab["declared"])
            a = forecast["3"]["arms"]
            training[str(i)] = int(gold <= set(a["Papr"])) - int(gold <= set(a["Open"]))
    assert len(training) == 125 and len(batches["answerable"]["test"]) == 345
    assert set(map(int, training)).isdisjoint(batches["mixed"]["test"])
    store("requests.json.gz", {"local": features, "batches": batches}, verify)
    store("dev_gain.json.gz", training, verify)


if __name__ == "__main__":
    prepare(common.arguments().verify)

