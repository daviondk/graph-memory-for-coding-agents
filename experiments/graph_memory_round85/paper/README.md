# Cache the Search or Cache the Answer?

[Download the three-page IEEE-format demonstration manuscript](paper.pdf) or [read its LaTeX source](paper.tex). The English working draft follows two spring trace sessions and compares exact archive exchange with local execution time. Human authorship and submission approval remain pending. The manuscript discloses assistance from OpenAI Codex.

[Watch the 30-second captioned walkthrough](../video/walkthrough.mp4) or download the [standalone viewer](../exhibit/spring-placement-demo.zip).

## Run the demonstration

From the sibling `exhibit` directory, run `python -B serve.py --port 8785`. Three requests reproduce the paper's examples.

- [Reuse a search at step 40](http://127.0.0.1:8785/?case=memo&step=40&plan=QueryMemo). A new query for F1 returns S0 and S2. Compare the 32-byte query-memo receipt with the zero-byte complete-search result.
- [Inspect an evicted list at step 47](http://127.0.0.1:8785/?case=sketch&step=47&plan=HybridLRU). The hybrid retains a sketch for S2. The dictionary-only plan requests four matching records.
- [Fit every list at step 70](http://127.0.0.1:8785/?case=dictionary&step=70&plan=HybridLRU). The paid dictionary holds all eleven lists in 285 of 287 bytes and the hybrid can answer locally. Figure 1 uses the comparison table in this [real browser capture](../exhibit/snapshot.webp).

## Rebuild and verify

Run `python -B build.py --verify` in this directory. The script checks the reported per-task and per-project contrasts, arm totals, byte identities, theoretical values, timing ledgers' published estimates, three executable SQLite scenes and the PDF. It requires Python, NumPy, PyMuPDF and Pillow. The study implementation and compressed archives are included in adjacent directories. Verification runs offline and does not repeat machine timings or run an agent.

Run `python -B build.py --build` to recreate the PDF. This adds the Tectonic compiler and a previously populated bundle cache covering IEEEtran, fontspec and TeX Gyre fonts. The command converts a crop of the archived WebP into a lossless PNG inside a temporary build directory and embeds it in the document. For independent visual inspection, `pdftoppm -r 120 -png paper.pdf page` renders all pages.

## Evidence

- The [spring transfer protocol and matched source projections](../transfer/REPORT_RU.md) establish which repository names were absent from the July roster. Runs 0 and 1 test the unchanged base codecs on those repositories.
- The [placement protocol](../placement/PROTOCOL_RU.md) compares paid, equal-budget caches of query answers and complete sources. The [additional controls](../controls/PROTOCOL_RU.md) were specified after these placement outcomes became known.
- The [hybrid protocol](../hybrid/PROTOCOL_RU.md) and [serialized format](../hybrid/FORMAT.md) govern the comparison on new executions of the same spring task panel.
- The [base-codec timing study](../latency/REPORT_RU.md) and [placement timing protocol](../hybrid_time/PROTOCOL_RU.md) distinguish CPU-side wall time from archive transfer. The [two-process TCP replay](../rpc/PROTOCOL_RU.md) includes actual upload and control frames with a controlled per-lookup server wait. The [repair study](../agent/REPORT_RU.md) separately evaluates task outcomes.
- The primary sources for comparison are [Dar et al., VLDB 1996](https://www.vldb.org/conf/1996/P330.PDF), the [Parquet encoding specification](https://parquet.apache.org/docs/file-format/data-pages/encodings/), and the [R84 exact compatibility proof](../../graph_memory_round84/theory/REPORT_RU.md). The numeric projections are drawn from the credited [SWE-rebench spring dataset](https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard-trajectories) and the [July dataset](https://huggingface.co/datasets/ibragim-bad/swe_rebench_07_2026_trajectories).

