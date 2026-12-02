# Which Searches Explain a File's Rank?

Four-page English working manuscript for the IEEE ICDE Demonstrations Track, including references. The exhibit replays ranked evidence in SQLite and lets visitors protect selected historical sources. The linked chapter shows why keeping two individually free sources can rule out a rank, and the evaluation measures the cost of the deployed sparse point solver. [Manuscript](paper.pdf) · [LaTeX source](paper.tex) · [SQLite exhibit](../exhibit/) · [Captioned video](../video/walkthrough.mp4) · [Track requirements](https://icde2027.github.io/cf-demonstrations.html)

For the live exhibit in a full checkout, run `python -B ../exhibit/serve.py --port 8777` from this directory. Open `http://127.0.0.1:8777/pins`. Choose G4, G6 or both, and compare the returned withdrawals and the exact SQL file rank. The case was selected by a rule registered before examining the outcomes.

## Source and build

The first manuscript figure reads the existing R75 SQLite screenshot. The second stacks two actual responses from the pinning exhibit. To refresh it with an active server, run `python -B capture.py`. Browser and font versions may affect the image.

Build from this directory in a full checkout with Tectonic, its cached IEEEtran/TeX Gyre resources, Python (including psutil, PyMuPDF and Pillow), and Poppler.

```powershell
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --render --verify
```

The checking script invokes the archived evidence verifiers, reaggregates the three-family measurements and all protected-subset answers, validates the F14 case and checks the four PDF pages, margins, images and hyperlinks. The point-query cutoff, sparse representation and external weighted Z3 control were tested in separately registered runs. Each run has its own matched control. The previous working draft preserves the more extensive unweighted and cross-agent measurements. [Weighted Z3 comparison](../external_solver/REPORT_RU.md) · [Sparse-point experiment](../point/sparse/REPORT_RU.md) · [Cutoff experiment](../point/REPORT_RU.md) · [Protected subsets](../pins/) · [Earlier manuscript](../../graph_memory_round76/paper/) · [Verification](verification.json)

## Before submission

Human authors need to confirm attribution, replace the draft author block and PDF metadata with names and affiliations, and review the scientific text and GenAI disclosure. The two matched comparisons measure exact weighted queries against dense state and against a general-purpose solver on three fixed panels. CodeStory has ten cases. The count of 150 pin pairs is conditional on both groups being individually free to retain. The study does not estimate the success of a code-generating agent or the time taken by a human reviewer. [ICDE disclosure guidelines](https://icde2027.github.io/cf-research-papers.html)
