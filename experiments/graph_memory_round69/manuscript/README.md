# Which Files Can Reach the Top *k* After a Search Is Withdrawn?

[Four-page working paper](paper.pdf) · [IEEEtran source](paper.tex) · [Offline interactive demonstration](../demo/file-reachability.html) · [ICDE Demonstrations call](https://icde2027.github.io/cf-demonstrations.html)

For each file and each possible latest retained search that contains it, the paper gives a checkable witness for its best attainable rank. The result requires strictly positive weights shared by all files in an event and the specified chronological tie-break. In one real trace the file ranks fourth and third in the two individual searches and first when both are retained. In a second trace it cannot rank first, with a different predecessor responsible at each latest search. The working manuscript includes a screenshot of the shipped HTML, a proof, the visitor workflow, and comparisons with exact bit-posting and suffix indexes, batched bitmaps and four historical SQLite layouts preserving every source event.

The browser and independent reference agreed on all 8,934 masks across 691 real windows, including 7,990 per-latest-event witnesses. The longest observed window contains nine searches. The larger timings use generated data with the corresponding output representation and workload explicitly stated. Historical database membership and winner-set requests use a separate interface from the detailed browser witness. On SWE, tagging three of 283 events added 17 bytes to the 1,568-byte source payload. The tagged database remained at 12 KiB and reduced whole-set p95 from 27.7 to 7.7 microseconds. The stronger materialized-answer control also retained the source and took 4.7 microseconds at 24 KiB. The paper concerns exact ranking under an intervention on the search history. [Retrieval evidence](../reachability/results.json) · [Bitmaps](../packed/results.json) · [Reversible SQLite layouts](../codec/results.json) · [Browser oracle](../demo/enumeration.json)

## Rebuild and verify

Use the following commands in this directory with Tectonic, Python, Pillow and PyMuPDF installed. A first build can use `tectonic paper.tex` to populate its resource cache.

```powershell
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --verify --render
python -B verify.py --verify --links
```

The verifier reconciles the three tables against primary numerical receipts, checks witness ranks, source bounds and workload sizes, checks the immutable demo link, and renders each US Letter page at 918 × 1,188 pixels. The final four pages were inspected visually. The publisher returned HTTP 202 for the CHARM DOI. GitHub served the HTML page on the first check and returned HTTP 503 on a repeat, at which point its pinned raw file returned HTTP 200 and matched the demo byte for byte. The other four PDF links returned HTTP 200. The paper figure is an exact crop of the verified browser screenshot. [Verification receipt](verification.json) · [Source checks](verify.py)

The title page reserves the author and affiliation fields for the researchers responsible for the submission. Acknowledgments disclose AI assistance. This is a working R69 manuscript. Its companion R68 draft remains available in its original directory.
