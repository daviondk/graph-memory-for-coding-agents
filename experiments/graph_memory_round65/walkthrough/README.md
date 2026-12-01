# First-read memory and agent navigation

[Watch the 104-second walkthrough](walkthrough.mp4) · [English captions](captions.srt) · [Download the interactive demo](../demo/first-read-memory.zip)

In the first replay, a single import observed in Mongoose changes which files enter the reading budget. In the second, the visitor switches two sources of evidence on and off and checks their top-three predictions against the next files actually opened by SWE-agent.

| Start | On screen |
| --- | --- |
| 0:00 | Open a Mongoose issue in the BugsJS replay |
| 0:10 | Find the target, `lib/query.js`, at BM25 rank 810 |
| 0:21 | Include direct imports. Its rank becomes 3 |
| 0:30 | Add co-change history. Its rank becomes 5 |
| 0:41 | Withdraw that import. Its rank becomes 812 |
| 0:53 | Switch to 179 observed next-file transitions. Search and imports give 99 top-three hits |
| 1:06 | Disable imports. Search alone gives 94 hits |
| 1:14 | Disable both signals. The baseline gives 72 hits |
| 1:25 | Enable imports alone. The total becomes 78 |
| 1:35 | Restore both signals and reveal the recorded next file, ranked second |

## Reproduce the recording

[record_demo.py](record_demo.py) unpacks the released ZIP, starts the enclosed server on a loopback port and operates the two screens in headless Microsoft Edge. It checks the Mongoose ranks against the HTTP responses and the displayed target text. For the navigation page, it independently calculates the number of hits in Python from the 179 saved transitions and checks it against the browser for every switch setting. Captions and synthesized English narration use [scenes.json](scenes.json).

Run `python -B record_demo.py` from this folder to rebuild the recording. Run `python -B record_demo.py --verify` to replay the interaction and verify the existing MP4. Requirements are Python, Playwright, Microsoft Edge, Pillow, NumPy, Windows Segoe UI and Microsoft Zira Desktop, plus FFmpeg and ffprobe on PATH. The recorder imports the project's shared media tools from round 55.

[Verification data](verification.json) includes the case, control states, recorded next path, ranks, source package hash, chapter times, ffprobe streams, the decoded frame errors and audio correlations. The 2,592-frame video decoded end to end. Each of the ten scenes was checked against a new browser render and its narration. A separate replay passed. The file lasts 103.68 seconds, occupies 3,026,159 bytes and uses 1280 × 816 H.264 with AAC audio. MP4 SHA-256 is `4b9364a745b07e0792cdff4220dbaa42d0be224a6954d73af1408dd16a1a32cb`.
