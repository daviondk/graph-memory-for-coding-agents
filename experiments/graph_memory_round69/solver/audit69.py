"""Independent arithmetic and public-evidence audit for the sealed benchmark experiment."""
import argparse
from collections import Counter
import math
from design69 import HERE, MODES, digest, read, write


def audit():
    panel = read("panel.json.gz")
    roster = read("roster.json")
    decisions = read("decisions.json")
    results = read("results.json")
    rows = {r["id"]:r for r in read("case-results.json.gz")}
    seal = read("decision-seal.json")
    assert all(digest((HERE / f).read_bytes()) == v for f,v in seal.items())
    passes = Counter()
    physical, full_sets, entered, generated, n_errors, no_signal = 0, 0, 0, 0, 0, 0
    switches = Counter()
    input_range, pads = [], []
    examples = []
    for c in panel:
        q = c["id"]
        e = c["observations"]
        passing = {line for r in e if r["match"] for line in r["lines"]}
        best = sorted([i for i in range(len(e)) if not e[i]["match"]],
                      key=lambda i:(-len(set(e[i]["lines"])-passing),-len(set(e[i]["lines"])),i))[0]
        assert c["selected"]["contrastive"] == [best]
        assert c["selected"]["first_failure"] == [next(i for i,v in enumerate(e) if not v["match"])]
        assert c["selected"]["recent"] == [len(e)-1] and c["selected"]["empty"] == []
        assert c["selected"]["full"] == list(range(len(e)))
        no_signal += not (set(e[best]["lines"]) - passing)
        info = decisions[q]
        full_sets += len(set(tuple(x) for x in c["selected"].values()))
        assert set(info["assignment"]) == set(MODES)
        assert set(v["call"] for v in info["assignment"].values()) == set(info["calls"])
        assert len(info["calls"]) == len(set(tuple(x) for x in c["selected"].values()))
        assert len({v["n_input"] for v in info["calls"].values()}) == 1
        for mode, assn in info["assignment"].items():
            assert assn["records"] == c["selected"][mode]
            pads.append(info["calls"][assn["call"]]["n_input"] - assn["unpadded"])
        for key, call in info["calls"].items():
            assert key == call["token_sha"] and call["n_input"] + 96 <= 3072 and call["n_output"] <= 96
            physical += 1
            entered += call["n_input"]
            generated += call["n_output"]
            n_errors += bool(call["transport_errors"])
            input_range.append(call["n_input"])
        by = rows[q]["by_mode"]
        passes.update({m:int(by[m]["full"]) for m in ("original",*MODES)})
        l,r = by["contrastive"]["full"],by["recent"]["full"]
        switches["wins" if l and not r else "losses" if r and not l else "ties"] += 1
        if l != r:
            examples.append({"id":q,"entry":c["entry"],"contrastive_pass":l,"recent_pass":r})
    assert physical == results["physical_calls"] == full_sets and generated == results["tokens_output"]
    assert entered == results["tokens_input"] and n_errors == results["transport_failures"]
    assert all(results["totals"][k]["full"] == p for k,p in passes.items())
    assert all(results["primary"][k] == switches[k] for k in ("wins","losses","ties")) or results["official_unscorable"]
    all_mixed = list(roster["eligible"].values())
    return dict(model_sha256=read("hardware.json")["model_sha256"], physical_calls=physical,
                per_call_equalized_input_tokens=[min(input_range),max(input_range)], padding_tokens_range=[min(pads),max(pads)],
                output_tokens=generated,transport_issues=n_errors,public_records_with_unique_failing_path_lines=len(panel)-no_signal,
                mixed_eligible=len(all_mixed), all_mixed_distinct={
                    "contrastive_vs_first_failure":sum(s["selected"]["contrastive"]!=s["selected"]["first_failure"] for s in all_mixed),
                    "contrastive_vs_recent":sum(s["selected"]["contrastive"]!=s["selected"]["recent"] for s in all_mixed)},
                full_suite_by_method=dict(passes),discordant_primary=examples)


if __name__ == "__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    checks=audit()
    if args.verify:
        assert checks==read("audit.json")
    else:
        write("audit.json",checks)
    print(checks)
