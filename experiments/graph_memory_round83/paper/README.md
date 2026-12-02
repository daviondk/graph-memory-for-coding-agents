# Can One Byte Restore Five Addresses?

An English two-page IEEE-format demonstration draft. On one real five-file Cursor search, the browser exposes three quite different SQLite results: a one-byte zero, a successful empty BLOB, and an absent row. The paper derives the worst-case positive payload under a four-word, 52-bit-per-word client budget and compares the index and literal-cache plans on all 1,023 held-out CursorRead1 requests. It includes the measured index construction/read tradeoff and the complete native-ID packing control on both Cursor panels.

[Read the PDF](paper.pdf) · [LaTeX source](paper.tex) · [Start the SQLite exhibit](../exhibit/README.md) · [Proof and exhaustive tests](../codec_theory/REPORT_RU.md) · [Codec results](../codec/REPORT_RU.md) · [Scan versus ordinal index](../codec/position_scan/REPORT_RU.md)

## Rebuild and check

Run the following commands from this directory. The standard verification uses Python 3.10+, NumPy, Pillow and PyMuPDF. Building additionally requires Tectonic with the IEEEtran and TeX Gyre resources cached locally, as in the R82 paper.

~~~sh
python -B build.py --verify
python -B build.py --build
~~~

The checker independently sums the per-task measurement file, recomputes the 10,000-resample paired interval, checks the width-five integer bound, replays the three exhibit queries, and encodes and decodes every native list across 2,098 recorded requests. It also checks the time comparison, PDF page geometry, embedded fonts, links, screenshot dimensions and printed numbers. The figure is cropped from the published browser capture. Both pages were rendered with Poppler and inspected.

The manuscript identifies the role of OpenAI Codex. Human authorship, affiliations, originality review and submission approval remain pending.
