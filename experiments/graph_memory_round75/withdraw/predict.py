"""Enumerate every eligible single-source deletion and seal the actions before gold scoring."""
from collections import Counter
import sys
from operators import SnapshotIndex, raw
from project import HERE, R74, read, save


def compute():
    snapshots = read(HERE/"snapshots.json.gz")
    previous = {v["id"]: v for v in read(R74/"official/predictions.json.gz")["rows"]}
    predicted = []
    counts = Counter()
    for scene in snapshots:
        iid = scene["id"]
        names = scene["paths"]
        base = raw(scene, None)
        assert [[names[p] for p in part] for part in base] == [
            previous[iid]["arms"][m] for m in ("frequency","fifo2","mix_fifo")]
        exact = SnapshotIndex(scene)
        limited = SnapshotIndex(scene, 2)
        worlds = []
        counts["cases"] += 1
        counts["paths_in_base"] += len(names)
        counts["occurrences_full"] += sum(exact.counts)
        counts["occurrences_three"] += sum(map(len,exact.tails))
        counts["occurrences_two"] += sum(map(len,limited.tails))
        for number, _, edits in scene["events"]:
            truth = raw(scene, number)
            assert truth == exact.affected(number) == exact.scan(number)
            truncated = limited.affected(number)
            assert truncated[0] == truth[0]
            counts["queries"] += 1
            counts["all_paths_considered"] += len(names)
            counts["touched_paths"] += len(edits)
            counts["affected_live_paths"] += sum(exact.counts[p] > 1 for p in edits)
            for view, i in [("freq",0),("text",1),("mix",2)]:
                counts[view+"_changed"] += truth[i] != base[i]
                counts[view+"_set_changed"] += set(truth[i]) != set(base[i])
                counts[view+"_err_two"] += truth[i] != truncated[i]
            worlds.append([number,truth,truncated[1:]])
        predicted.append({"id":iid,"base":base,"worlds":worlds})
    return {"counts":dict(counts),"rows":predicted}


if __name__=="__main__":
    result=compute()
    save(HERE/"predictions.json.gz",result,"--verify" in sys.argv)
    print(result["counts"])
