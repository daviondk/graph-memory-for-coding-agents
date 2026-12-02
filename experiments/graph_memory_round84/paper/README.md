# ICDE demonstration manuscript

[Read the three-page IEEE-format working draft](paper.pdf). Two runnable SQLite views illustrate a query for the most recent search and a query over every qualifying earlier search in a session. The historical cost table uses matched operations and ordered file-ID evidence. The proof concerns one fixed-size client cell and a bounded positive reply alphabet.

For the shortest demonstration, extract the [reviewer ZIP](../package/ordered-provenance-review.zip), run `python review.py` and follow the loopback address. Only standard Python 3.10+ with SQLite is needed. The first screen also has a [24-second captioned walkthrough](../video/walkthrough.mp4). The historical screen contains a second, separate recording of native file opens. [Research evidence](../REPORT_RU.md) · [Reviewer instructions](../package/REVIEWER.md)

**Verification.** From this directory use `python -B build.py --verify` to check the ledger, confidence interval, theoretical constants, printed numbers, embedded fonts, links, screenshots and page count. Use `python -B build.py --build` to rebuild from the two archived browser screenshots and TeX. Both modes use NumPy, Pillow and PyMuPDF. Building additionally requires Tectonic with IEEEtran, fontspec and TeX Gyre fonts in its local cache.

This is a working manuscript. Human author names, affiliations, originality review, approval and submission are pending. It discloses AI assistance. The demonstration call allows four pages including references and encourages a video. [Official ICDE demonstration call](https://icde2027.github.io/cf-demonstrations.html)
