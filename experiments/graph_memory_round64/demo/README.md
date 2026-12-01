# Graph memory for file retrieval

Download and extract [graph-memory-demo.zip](graph-memory-demo.zip). From the extracted folder run `python -B serve.py` and open the loopback address printed in the terminal. The default is `http://127.0.0.1:8754/`. Use `--port 0` for an available port. Use Python 3.10+ with SQLite's JSON functions. The package contains its data and the two ranking implementations. The server serves local assets and reads the bundled SQLite files. Opening a commit link in the browser leads to GitHub.

## A file enters the reading budget

The first page starts on one of 345 public positive Agent Retrieval Bench tasks. The frozen candidate generator is CodeNib, Qwen3-Reranker-4B over Qwen3-Embedding-4B. On the opening Playwright case the candidate `dashboardApp.ts` was 16th in the original retrieval. It moves to first with paths and history. Expand **Inspect participating files** and clear **Use d8c56b0253** to retract the source commit; the same file now ranks ninth. Switch **Reveal benchmark relevance** to check coverage. The service runs the ranking again on the selected observations. Multiple source commits can be retracted simultaneously at the same revision. The underlying data are read-only, and another query starts with its full history.

Compare **Co-change counts** to **Preserve the history top ten**. The second rule uses the same ten candidates at the front and applies the path-plus-history preference within each band. It can change the first five while preserving the ten-file set for any selected subset of evidence. On queries without an explicit historical anchor, every rule falls back to native ranking. All 345 tasks, including unchanged and adverse cases, are accessible through the query selector. Four edit2ripple cases were excluded from interventions prospectively; their input view uses native fallback.

## A connection expires

Open **SQLite updates**. This separate workload uses three observed Python Git prefixes and exact eight-slot memory. On w3lib, move the slider from zero to one and inspect the evicted observation. At eight simulated single-file edits, every former positive neighbor score has expired. Switch score rules and inspect the byte count for the two SQLite implementations. The operator boundary, actual BLOB lengths and identical aggregated responses are visible. hpack and atomicwrites show cases where the alternative source representation costs more or produces a tie. Use **Back to file retrieval** to return to the benchmark.

The two workloads use different windows. The retrieval page uses up to eight qualifying joint changes for each known input file within 64 past Git transitions; the SQLite-update page advances the clock on single-file changes. Storage measurements from the second page and static retrieval quality from the first have separate denominators. [CodeNib results](https://docs.codenib.ai/evaluation/agent_retrieval_bench/) · [Agent Retrieval Bench](https://arxiv.org/abs/2607.24882)

## Reproduction from a research checkout

`python -B build.py --verify` reconstructs the benchmark SQLite file. `python -B verify.py --verify` checks the real ranker against recorded predictions, counterfactuals, and gold isolation. `python -B package.py --verify` checks byte-for-byte packaging. The bundled age workload has its own instructions under `age/README.md`. Full trial logs and methods are linked in the [research report](https://github.com/daviondk/graph-memory-for-coding-agents/blob/research/graph-memory-round20/experiments/graph_memory_round64/REPORT_RU.md).
