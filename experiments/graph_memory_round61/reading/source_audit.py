"""Audit only release filenames and published counts. No task, patch, or trajectory content."""
import argparse
from collections import Counter
import json
import math
from pathlib import PurePosixPath
from statistics import mean, stdev
from urllib.request import Request, urlopen
from data import HERE, SRC, encode, read

GIT = "12ad6ab14e18e9378e1e293c9edbc3f7ce43d27b"
HF = "12c65bd15e2559bc808065565e941ee7bbbd008f"
TREE = f"https://api.github.com/repos/jiayuanz3/SWEContextBench/git/trees/{GIT}?recursive=1"
HF_API = f"https://huggingface.co/api/datasets/jiayuanz3/SWEContextBench/revision/{HF}"


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent":"swecontext-release-audit"}),timeout=30) as resp:
        return json.load(resp)


def inventory():
    tree, hf = fetch(TREE), fetch(HF_API)
    assert not tree["truncated"] and tree["sha"] == GIT and hf["sha"] == HF
    paths = [PurePosixPath(row["path"]) for row in tree["tree"] if row["type"] == "blob"]
    cases = [p for p in paths if p.parts[0] == "cases"]
    lite = sorted(p.stem for p in cases if p.parts[1] == "SWEContextBench Lite")
    return dict(git=GIT,hf=HF,github_tree_api=TREE,hf_api=HF_API,case_file_counts=dict(Counter(p.parts[1] for p in cases)),
                github_root=sorted({p.parts[0] for p in paths}),hf_files=sorted(v["rfilename"] for v in hf["siblings"]),
                lite_case_ids=lite)


def mcnemar(w,l):
    return min(1.,2*sum(math.comb(w+l,k) for k in range(min(w,l)+1))/2**(w+l))


def counts(meta):
    lite = {r["task"] for r in read(SRC / "inputs.json.gz")[:99]}
    official = set(meta["lite_case_ids"])
    assert len(lite) == len(official) == len(lite & official) == 99
    # Values from REM (Table 11 and Sec. 5.1) are marginal totals and a pooled joint table.
    rem = (27,29,26)
    base = (23,26,25)
    w,l = 20,12
    both = sum(rem)-w
    assert sum(base)-l == both and sum(rem)-sum(base) == w-l
    delta = [100*(r-b)/99 for r,b in zip(rem,base,strict=True)]
    # t interval across three replicate differences, conditional on the fixed 99 tasks.
    half = 4.302652729911275 * stdev(delta) / math.sqrt(3)
    # Frechet support for original benchmark Oracle Summary vs No Context (Table 4).
    pairs = [(34-both, 26-both) for both in range(27)]
    p_range = [mcnemar(*pair) for pair in pairs]
    return dict(official_lite_overlap=len(lite & official),ours_with_end_to_end_solver_outcome=0,
                rem=dict(reps=3,total_pairs=297,rem_per_rep=rem,base_per_rep=base,rem_only=w,base_only=l,
                         both_resolved=both,neither=297-both-w-l,per_rep_delta_pp=delta,
                         pooled_exact_mcnemar=mcnemar(w,l),mean_delta_pp=mean(delta),
                         conditional_three_replicate_t95_pp=[mean(delta)-half,mean(delta)+half]),
                zhu_oracle_summary_vs_no_context=dict(n=99,oracle=34,baseline=26,possible_discordant_endpoints=[pairs[0],pairs[-1]],
                                                       possible_exact_mcnemar=[min(p_range),max(p_range)]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh",action="store_true",help="Refetch only pinned public file-tree metadata")
    args = ap.parse_args()
    file = HERE / "release-metadata.json"
    if args.refresh:
        data = inventory()
        file.write_bytes(encode(file.name,data))
        (HERE / "published-counts.json").write_bytes(encode("published-counts.json",counts(data)))
    else:
        assert encode("published-counts.json",counts(read(file))) == (HERE / "published-counts.json").read_bytes()
    print("PASS: release IDs, official 99-task overlap, published aggregate arithmetic")
