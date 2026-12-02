# Can This File Rank Second?

Four-page English working draft for the IEEE ICDE Demonstrations Track, including references. A visitor selects a real coding-agent session and file, changes the retained searches and verifies the resulting rank. The companion explanation view asks which minimum change reaches second place and which minimum set of current decisions would rule it out. Author names, affiliations and final human review are pending. [Paper](paper.pdf) · [Narrated demonstration, 64 s](../video/walkthrough.mp4) · [LaTeX](paper.tex) · [Official call](https://icde2027.github.io/cf-demonstrations.html)

## Run both views

From the **paper** directory of the full checkout, run the command below. The server builds a temporary normalized SQLite archive and listens on the loopback interface. The terminal prints the explanation URL. Open the root path on the same host and port for the all-session explorer.

```powershell
python -B ../explain/explain_app.py --port 8766
```

In the archive explorer, **A grouped withdrawal** shows F4 moving from fourth to second when E3 is removed. Its own mentions remain. In the explanation view, the 16-event example shows how one withdrawal reaches the requested position and how four preserved decisions jointly exclude 7,104 assignments. The two explanation examples support interactive selection of files and masks. The archive explorer supports all 308 sessions. [Archive explorer](../service/README.md) · [Explanation view](../explain/index.html)

## Evidence and scope

The point-query study returns one witness for a named file. The bitmap study compiles the complete set of runner-up worlds for all files. The tables report in-process CPU execution on real traces and include index construction. The HTML, HTTP, SQL replay and live agent task success are outside the timing measurements. Table II's longest stratum contains only four recorded windows. A separate external materialization study supplied four long Moatless tasks, with three wins over the best per-task scalar control, and thirteen shorter windows, with no such wins. [Point queries](../position/timing-summary.json) · [Whole-window bitmap timing](../bitmap/summary.json) · [External measurements](../bitmap_external/results.json) · [Certificate lengths](../explain/summary.json)

The complexity statements refer to explicitly given, potentially unbounded event histories with the stated source widths and withdrawal units. The live archive limits a window to 16 events. URLs in the paper identify the implemented exhibit, primary publications, proof artifacts and trajectory snapshot. [Complexity and related work](../prior/REPORT_RU.md) · [Recorded data release](https://huggingface.co/datasets/ibragim-bad/swe_rebench_07_2026_trajectories/tree/cdae27cdd16673f0c682871ad55d325f24cc7020)

## Build and verification

Use Tectonic with a cached IEEEtran bundle and TeX Gyre fonts, and Python with Pillow and PyMuPDF. The tested host used Python 3.14, Pillow 12.2.0 and PyMuPDF 1.27.2.3. On this host the Tectonic executable resolves via PATH.

```powershell
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --render --verify
```

The verifier recomputes timing summaries from the underlying repeated runs, reconstructs the example ranks with rational arithmetic, and checks the certificate-length distributions against per-file decisions. It compares Fig. 1 with the exact crop of the live browser screenshot, checks paper dimensions and outgoing links, renders all four pages, and verifies the recorded digests. Preview images are regenerated in the ignored `.preview` directory. [Verification receipt](verification.json) · [Browser/HTTP checks](../service/verification.json) · [Explanation UI checks](../explain/interface-verification.json)
