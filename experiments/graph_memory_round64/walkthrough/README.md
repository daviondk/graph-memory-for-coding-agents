# Graph memory for file retrieval

[Watch the 88-second walkthrough](walkthrough.mp4) · [English captions](captions.srt) · [Interactive demo download](../demo/graph-memory-demo.zip)

In a Microsoft Playwright code review, the same candidate file, `dashboardApp.ts`, ranks 16th in CodeNib’s original list, ninth using paths, third using co-changes and first using both. Retracting commit `d8c56b0253` returns the file to ninth place. All four rankings use the same twenty candidates. The recording then opens a separate SQLite example where eight simulated edits to a w3lib file expire its past co-change evidence.

| Start | Action |
| --- | --- |
| 0:00 | Open the public Playwright review-context case |
| 0:11 | Locate the file in the original CodeNib ranking |
| 0:19 | Switch to paths |
| 0:29 | Switch to historical co-changes |
| 0:38 | Combine path and history evidence |
| 0:46 | Inspect the contributing commit |
| 0:55 | Retract it and read the new rank |
| 1:06 | Open the w3lib update workload |
| 1:18 | Advance the selected file by eight edits |

## Verification and reproduction

[record_demo.py](record_demo.py) extracts the released application, starts its local HTTP server and drives its controls in headless Microsoft Edge. Each retrieval scene records its observed rank and checks the twenty returned candidate indices. On the update page it checks all eight displayed scores and the packed map. The amber highlight and mouse pointer guide the reader. Captions and synthesized English narration use the text in [scenes.json](scenes.json).

Run `python -B record_demo.py` from this folder to rebuild the MP4. Run `python -B record_demo.py --verify` to capture the same states again and verify the existing file. Reproduction uses Python with Playwright, Pillow and NumPy, Windows with Microsoft Edge, Segoe UI and the English Microsoft Zira Desktop voice, and FFmpeg with ffprobe on PATH. The recorder imports the shared project media helpers from round 55.

[verification.json](verification.json) records the package SHA-256, five observed candidate orders, the source commit, w3lib scores and per-scene audiovisual checks. The nine scenes were replayed against the pinned package. FFmpeg decoded the complete 1280 × 816 H.264/AAC recording and checked a rendered frame and narration in each scene. The file lasts 88.12 seconds and occupies 2,471,636 bytes. MP4 SHA-256 is `b1bb7b70b4cde22cfdc73377d5abbcbb0818f5e885bc61ff93cc6e70549c4f93`.
