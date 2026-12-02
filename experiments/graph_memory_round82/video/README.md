# What survives a memory release?

[Watch the English walkthrough](walkthrough.mp4) · [Read the subtitles](captions.srt) · [Inspect the six checkpoints](verification.json).

[![Two histories show the same cached bits and produce different ranked answers](poster.jpg)](walkthrough.mp4)

The clip records the live R82 browser exhibit. Its first scene is a constructed pair with exact fractional votes and traced SQLite access. Its second scene uses archived decisions from one SWE-rebench run 4 session.

1. Both histories previously returned A, B, C. Their two cached bits match. The same incoming search asks about q4.
2. Open **Inspect original evidence** on both histories. One contains q4 and the other r4. Each reader needs one SQLite lookup. The correct third file is q4 on the left and C on the right. Only the right history needs the old source restored.
3. Change **Retained metadata** from **2 bits** to **4 bits** and click **Run both decisions**. The fourth bit differs, so neither reader needs SQLite for q4. For eight equally likely probes, the minimum lookup frequency in this family falls from 75% to 50%.
4. Open **Recorded session** and choose **Claude Code run 4**. At search 5 the hindsight policy keeps group 0. At search 6 the online policy admits 28 mentions and the hindsight policy admits two. Over the eleven searches, the totals are **489 online and 411 with hindsight**. The displayed example has the largest absolute saving in its panel. The ledger charges one unit of rent per retained mention and four per admitted mention. It excludes the cost of obtaining the information used to plan placement.

## Reproduce

From this directory, the following commands use Python, Pillow, Playwright for Python, Microsoft Edge and FFmpeg with libx264, libass and ffprobe on PATH. The recorder starts its own loopback server. A capture task continuously samples the real browser viewport while a second task operates the controls. Identical consecutive frames retain their measured display time. The lossless intermediate uses the system temporary directory.

```sh
python -B ../exhibit/check.py --browser
python -B record.py --quick
python -B record.py --verify
python -B record.py
```

The first check exercises all 72 budget/probe combinations, both session panels, invalid queries and the desktop/mobile controls. It preserves the exhibit screenshot. The quick video check decodes the complete MP4 and validates file hashes. The full check opens a fresh browser, reconstructs the two answers from the evidence using fractional votes, checks each displayed placement row against the archived decisions, and compares decoded video regions to the corresponding browser state. It also checks two visible subtitle lines per chapter, text boundaries and the poster. The final command creates a new recording and replaces this directory's media and verification files. The [timeline](timeline.json) uses the actual capture times.

The independent scientific artifacts describe the [cache decision](../retention/bound/cache_boundary.py) and the [rolling placement protocol](../retention/PROTOCOL.md).
