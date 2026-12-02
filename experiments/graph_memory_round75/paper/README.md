# Which Searches Explain a File's Rank?

Four-page English author draft for the IEEE ICDE Demonstrations Track. It describes a real SQLite replay, including the F8 example and the effect of dynamically changing which evidence a visitor can inspect. Author names, affiliations and final human review are pending. [Paper](paper.pdf) · [LaTeX source](paper.tex) · [Narrated exhibit](../exhibit/video/walkthrough.mp4) · [Official call](https://icde2027.github.io/cf-demonstrations.html)

## Run the exhibit

From this directory in the full research checkout, run the command below and open the loopback address it prints.

```powershell
python -B ../exhibit/serve.py --port 8775
```

In the guided case at `/case?mask=7`, clear **Keep E1**, inspect F3 as the new leader, then clear **Keep E2**. F8 goes from eighth to sixth to second while its score stays at 1/5. Restore only E1 to see the fourth possible state. At `/rivals`, inspect pinned F43 and F44 to see why F45 cannot become second. The other selectable case shows how a narrower first branch can still yield more visited states. The same server supplies an all-sessions SQLite explorer and a view of shortest changes and minimum locks. The source archive uses anonymous per-session file identifiers. [Interactive exhibit](../exhibit/) · [All four independently verified orders](../prior/example.json)

The static source-scope experiment spans 308 archived sessions and 108 tasks. The 3,434 attainable changes are file–window–policy cases, with nested windows and overlapping policies. The adaptive search comparison counts queue removals with a shared rank oracle. Selecting two currently higher rivals by their withdrawable support preserves shortest witnesses and can prove impossibility with a pair of pinned files. The separate first-query study times full preparation and search from raw in-memory events on a stratified sample of 76 queries. The archive replay measures consequences of removing observed evidence under a fixed rule. [Source-scope oracle and method](../prior/REPORT_RU.md) · [Matched shortest-witness benchmark](../rivals_cold/results.json) · [Cheap impossibility control](../rivals/ZERO_RU.md) · [Certified external optimizer](../optimizer/results.json)

## Build and verification

Use Tectonic with a cached IEEEtran bundle and TeX Gyre fonts, Python with Pillow and PyMuPDF, and Poppler's `pdftoppm` on PATH. The following commands build the PDF, render every page and compare the resulting claims and checksums with the stored receipt. All figures come from the working services' browser captures.

```powershell
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --render --verify
```

The verifier recomputes source-scope and BFS totals from individual window receipts and checks the latency table against 1,368 raw first-query timing observations for the three BFS/layer plans. For the external replication, it independently replays all legal masks, verifies all three plans on 148 cases, and recomputes task-omission sensitivity from 2,664 timing observations. It also checks the 76 unconditionally certified solver outcomes and 912 observations of the separate matched Z3 timing series. It verifies all four guided-example ranks, the screenshot crops, the PDF links, page dimensions, rendered-page digests and the four-page limit. Poppler renders land in the ignored `.preview` directory. From `../prior`, `python -B audit.py --verify` independently sorts every world and issues actual HTTP requests to the SQLite server. [Verification receipt](verification.json)
