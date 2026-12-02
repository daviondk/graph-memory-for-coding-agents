# A SQLite walkthrough of agent-memory rank explanations

Open [walkthrough.mp4](walkthrough.mp4). The video is an H.264/AAC MP4, 1280 × 816, 79.24 seconds and 1,759,724 bytes, including English on-screen captions. An [SRT copy](captions.srt) contains the text of all twelve scenes. The first 41 seconds include the original narration. The later chapters use on-screen captions. [Demonstrations Track video guidance](https://icde2027.github.io/cf-demonstrations.html)

| Time | Recorded interaction |
| --- | --- |
| 0:00–0:41 | Withdraw E1 then E2 in SQLite and move F8 from rank 8 to rank 2. |
| 0:41–1:01 | Change the price objective for F09. Four groups contain 59 mentions and five groups contain 42. |
| 1:01–1:05 | Protect G4 in the F14 case. An alternative witness costs 19 mentions and ranks F14 second. |
| 1:05–1:10 | Protect G6 on its own. Another witness attains the same price and position. |
| 1:10–1:15 | Protect both. No admissible history reaches rank two. |
| 1:15–1:19 | Protect G7 alone. SQL verifies the second place at 25 mentions. |

The last four chapters are a real browser recording of the [SQLite exhibit](../exhibit/). The verifier fully decodes the final video, compares eight archived frames with the preceding film, repeats all four pin interactions, verifies the requested rank in the live DOM and compares the encoded UI, including the individual check marks, with the live browser state. The recorder can start a temporary loopback exhibit server when an existing server is unavailable. Python, Playwright with its recorder, Edge/Chrome or bundled Chromium, Pillow, FFmpeg with libass, and ffprobe are required.

```powershell
python -B record.py --verify
```

Regenerating with `python -B record.py` records a fresh live session and overwrites this directory's video and recording receipts. Browser scheduling affects chapter times on fresh recordings. [Chapter times](timeline.json) · [Verification](verification.json) · [Previous video source](../../graph_memory_round76/video/)
