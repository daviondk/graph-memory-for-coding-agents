# Which Searches Keep a File in First Place?

Four-page English working manuscript for the ICDE 2027 Demonstrations track. Visitors can withdraw the two search groups needed for F6 to overtake F18 in an actual Moatless history. In the Claude Code scene, they can switch the objective and see why withdrawing two smaller groups removes fewer file mentions than the best single group. The first figure is a vector diagram generated from the SQLite response. The second is a capture of the English exhibit after applying the cheaper witness. [PDF](paper.pdf) · [LaTeX source](paper.tex) · [Watch the English walkthrough](../video/walkthrough.mp4)

The paper compares exact witnesses with a scalar reference, a conditional algorithm and a matched sparse representation. Separate experiments test bounded short windows, longer observed chains and unequal withdrawal prices. It also distinguishes the companion runner-up query planner's measurements from the two interactive scenarios. [Unit-cost results](../margin/results.json) · [Sparse control](../margin/sparse/results.json) · [Priced read phases](../margin/priced/phases/summary.json) · [Planner](../planner/summary.json)

## Try both examples in English

From this directory, start the local SQLite service with `python -B ../exhibit/serve.py`, then open the [English exhibit](http://127.0.0.1:8780/?lang=en). In the opening Moatless example, apply the suggested withdrawal. F6 overtakes F18 and F32 takes first place. Switch to the Claude Code example and minimize file mentions. Withdrawing G0 and G2 removes 16 mentions, four fewer than the best single-group choice. The tables show how each decision changes the ranks. [Exhibit and API guide](../exhibit/README.md) · [Walkthrough transcript](../video/captions.srt)

## Reproduce the PDF

Run `python -B build.py --verify` to validate the distributed PDF against the archived measurements and SQL responses. The check covers all four IEEE Letter pages, content bounds, embedded fonts, the vector diagram, the screen capture, both displayed minimum witnesses and the benchmark tables. It needs Python with PyMuPDF and Pillow in a full checkout. The paper links to fixed research revisions.

Run `python -B build.py --build` to regenerate the PDF with Tectonic and its cached IEEEtran and TeX Gyre resources. The script creates the vector figure and crops the exhibit capture in a temporary directory, validates the output, then updates the final PDF. It can use Arial on Windows or DejaVu Sans on Linux. On another system, set `PAPER_FIGURE_FONT` to an embeddable TrueType sans-serif font. Both commands run offline. [Build and verification](build.py)

## Submission status

The call requests an original English IEEE-format PDF of up to four pages, including references. Its submission deadline is December 7, 2026, 11:59 p.m. Anywhere on Earth. A demonstration video is encouraged, up to five minutes and 50 MB. The draft's acknowledgments identify the generated text, figures, implementation and research assistance. Human authors must supply their identities and affiliations, verify originality and conflicts, and take responsibility for the final manuscript. The draft has not been submitted. [Demonstrations call](https://icde2027.github.io/cf-demonstrations.html) · [ICDE disclosures and conflicts](https://icde2027.github.io/cf-research-papers.html)
