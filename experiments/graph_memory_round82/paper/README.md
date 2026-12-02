# What Survives a Memory Release?

An English IEEE-format working draft for the ICDE Demonstrations track. The three-page paper features a SQLite exhibit that reveals the archive cost of updating a ranked view after old evidence is released. It includes a sharp bound for one explicit family, measured online placement costs on recorded searches, and a matched implementation comparison on two coding agents. [Read the paper](paper.pdf) · [LaTeX source](paper.tex) · [Launch instructions](../exhibit/README.md) · [English walkthrough](../video/walkthrough.mp4)

The source and PDF include an AI-use acknowledgment and placeholders for human author names and affiliations. Human authorship, originality review and submission approval remain open. The conference allows up to four pages, including references. [Official demonstration call](https://icde2027.github.io/cf-demonstrations.html)

Run `python -B build.py --verify` to validate the distributed PDF against the archived source measurements. Building with `python -B build.py --build` also requires Tectonic with cached IEEEtran and TeX Gyre resources, PyMuPDF, ReportLab and Pillow. The chart is regenerated from the decisions of the recorded session shown in the live exhibit.
