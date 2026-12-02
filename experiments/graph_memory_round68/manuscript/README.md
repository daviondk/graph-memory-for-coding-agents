# What Should a Coding Agent Remember When a Search Is Withdrawn?

[Four-page working manuscript](paper.pdf) · [LaTeX source](paper.tex) · [Offline demonstration](../demo/search-event-memory.html) · [Narrated walkthrough](../walkthrough/walkthrough.mp4)

The demonstration lets a visitor withdraw specific search results from recorded Claude Code sessions, recover an evicted event, inspect its original votes and compare three memory records. The same withdrawal can legitimately yield different recommendations depending on whether the service promises to refill the window. In the retained histories, the two rules disagreed in 15 of 532 one-event withdrawals. Both full and compact graphs reproduced all 4,600 combinations across the two memory windows and withdrawal rules. [Trace-level results](../event_retraction/claude/REPORT_RU.md) · [Browser oracle](../demo/node-check.json)

The joint minimum used 201 of 669 original event–file links on the main panel. A union of two separately optimized records reached the same size, as did greedy deletion under the weaker visible-output contract. Both full and compact packed SQLite files used 36 KiB. At 48 KiB, a materialized block was faster on the measured warm workload. The paper also reports the separate MiMo search-only evaluation, including all 135 withdrawals with a spare event, the 12 distinct interventions and the observed next-read result. These endpoints distinguish faithful replay, serving cost and predictive utility. [Joint minimum](../archive/REPORT_RU.md) · [Visible-output comparison](../output_only/REPORT_RU.md) · [Serving measurements](../sql_index/REPORT_RU.md) · [MiMo results](../transfer_plan/mimo/results.json)

## Build and verification

From this directory in a checkout containing the linked experiment receipts, run the following PowerShell commands. The first command recreates the paper figure from the actual checked browser screenshot.

```powershell
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached paper.tex
python -B verify.py --verify --render
```

The build used Tectonic 0.17.0, IEEEtran, Python 3.14.4, Pillow 12.2.0 and PyMuPDF 1.27.2.3. On a first installation, `tectonic paper.tex` populates the TeX resource cache. The checked PDF occupies 98,185 bytes. Its SHA-256 is `800b12dce36f18c63d44498b02fae9c7f6cc8d5d3e9a6e1bbe170c9a01ce8c54`. Font and renderer versions can affect PDF and raster hashes. [Verification receipt](verification.json)

The verifier reads the published numerical receipts, checks every row of the three tables, independently scores next-read hits in the MiMo intervention records and checks the actual votes behind the illustrated example. It verifies page count and text bounds, the unscaled screenshot crop, the embedded figure and ten PDF hyperlinks. Use `python -B verify.py --verify --links` for current HTTP reachability. All ten links returned HTTP 200 in the delivery check. Use `node ../demo/check.js --verify` to rerun the embedded JavaScript against the original filename oracle. The offline manuscript verifier compares the resulting sealed receipt. [Figure source](figure.py) · [Verification code](verify.py)

All four US Letter pages were rendered at 918 × 1,188 pixels and inspected. Page 1 introduces the two deletion rules and explains their votes. Page 2 shows the real interface and scoring equation. The two tables on page 3 distinguish withdrawal error from retained link count. The final page reports physical measurements, an external data point, limitations and references. The screenshot, ranks, column boundaries and table labels are visible in the final PDF. Adding `--render` recreates the local page proofs in `.preview/`.

## Manuscript status

This is an alternative working draft for the ICDE demonstration track. The title page retains the prior manuscript's authorship placeholder. Final author names and affiliations are pending. The acknowledgments describe AI assistance with the research and writing. [ICDE demonstration call](https://icde2027.github.io/cf-demonstrations.html)
