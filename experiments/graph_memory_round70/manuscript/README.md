# Which Files Can or Must Reach the Top *k* When Search Evidence Is Pinned?

[Four-page IEEE working paper](paper.pdf) · [LaTeX source](paper.tex) · [Offline browser demonstration](../demo/pinned-reachability.html) · [IEEE ICDE Demonstrations call](https://icde2027.github.io/cf-demonstrations.html)

A visitor can require any subset of historical search events to remain active. For each file the interface explains whether a top-*k* result is guaranteed, possible under some interventions, or impossible. It provides witnesses for best and worst ranks conditional on the file being present, and an absence witness whenever permitted. In one real episode F1 moves from seventh to second when optional E70 is withdrawn with E73 pinned. With E52 and E61 pinned, the same file is always present but ranges from third to eighth. The embedded figure is an exact crop of the distributed interface. [Original observations](../boundary/example.json) · [Guaranteed membership and adverse example](../necessary/results.json) · [Verified interface](../demo/browser.json)

On 283 latest-pinned SWE snapshots the ordered positive-vote model gives 920 possible and 457 guaranteed file–window incidences. Eleven pairs need an earlier rank calculation after the final-witness checks. In 47 mixed read states a different historical pinning heuristic lowers retained memberships from 434 to 293 while lowering next-read coverage from 25 to 21. The paper compares the same-number recent and hash pinning controls and a same-size ordinary ranking. A separate SQLite workload measures reversible storage serving the free-history API. On 283 durable commits and 2,264 reads, raw/tagged medians are 146.4/147.9 ms and whole-set p95 latencies are 53.0/47.4 µs. A separate warm range-read experiment decoded the full reversible rows and applied the exact free-history projection before enumerating all pin-compatible masks. This classification returns membership, possible absence and all attainable top-three positions of each original file. The timing measures this enumeration, distinct from the two canonical rank witnesses. Raw/tagged p95 was 625.2/282.9 µs on SWE at 32 KiB and 40.4/30.8 µs on SWE-agent at 16 KiB. Single-mask replay favored raw rows on both panels. For the separate query returning the best and worst rank conditional on presence (ranks ≥4 grouped) and possible absence, raw/tagged canonical-witness p95 was 196.9/100.7 µs on SWE and 50.5/33.3 µs on SWE-agent. Exhaustive evaluation of those same endpoints on SWE-agent was faster at 41.9/31.6 µs. [Pinned policies](../pinned/results.json) · [Strict-score checks](../boundary/results.json) · [WAL measurements](../live/results.json) · [Arbitrary-pin range queries](../projected/packed-results.json) · [Clipped rank endpoints](../dispatch/timing.json)

The favorable score-mask argument is due to Imber and Kimelfeld's binary-voter theorem. The paper attributes that argument, shows how to obtain both conditional rank witnesses when withdrawals change tie order, and separates possible absence. In the 47 mixed read states, freezing the all-active tie order produced four false guarantees and changed 35 of 426 ordered prefixes. On 95 external SWE-agent windows the two orders agreed for all 139 masks. [AAMAS paper, Theorem 4.6](https://archive.illc.uva.nl/AAMAS-2021/pdfs/p647.pdf) · [Measured order control](../order/results.json) · [Related-work audit](../related/REPORT_RU.md)

## Rebuild and verify

Run in this directory with Tectonic, Python, Pillow and PyMuPDF installed. The first compilation can fetch missing fonts from the Tectonic bundle. The cached build then works offline.

```powershell
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --verify --render
python -B verify.py --verify --links
```

The verifier reconstructs the two rank ranges from the original four events with exact fractions, checks every row of the three tables against primary data, reconciles the real-window and exhaustive browser counts, checks the figure crop pixel for pixel and renders each US Letter page at 918 × 1,188 pixels. The optional links check verifies the immutable online HTML against the local artifact. The final PDF has four inspected pages. [Verification receipt](verification.json) · [Verifier](verify.py)

Author names and affiliations remain placeholders. The acknowledgment discloses AI assistance. The earlier unpinned version remains available as a separate [R69 manuscript](../../graph_memory_round69/manuscript/paper.pdf).
