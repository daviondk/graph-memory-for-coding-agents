# Source protection in two archived histories

[Watch the English walkthrough](walkthrough.mp4) · [Read the captions](captions.srt) · [Open the interactive exhibit](../exhibit/README.md).

[![A browser compares the full-history and selected-world top three](poster.jpg)](walkthrough.mp4)

The recording follows seven actions in a live Edge browser connected to the local SQLite exhibit. English subtitles occupy their own band below the interface. The MP4 has no audio.

| Scene | On screen |
|---|---|
| 1 | F1 leads with either the fixed source alone or every source. |
| 2 | **Show counterexample** keeps G1 alongside the fixed source. F2 takes first place and F1 falls to third. |
| 3 | **Protect minimum** protects G0 for one extra mention and preserves F1 in both allowed worlds. |
| 4 | In the second window, G0 and G1 cost four mentions. They guarantee the same top-three members with or without G2. |
| 5 | Select **Exact top-three order**. With G2 absent, F3 and F2 get 273 units each and F3 wins the tie. |
| 6 | Check **Keep in world** for G2. F2 reaches 312 and regains second place. G2 is optional, so the order still lacks a guarantee. |
| 7 | **Protect minimum** also protects G2. This guarantees the original order at a total cost of 31 additional file mentions. |

## Reproduce

From this directory, use Python 3.10+, Pillow, Playwright for Python with its video recorder, Microsoft Edge and FFmpeg with libx264, libass and ffprobe on PATH. The recorder starts and stops its own local server. It reuses the repository's R79 encoder and opens both R81 archived examples over HTTP.

```sh
python -B record.py --quick
python -B record.py --verify
python -B record.py
```

The first command decodes the complete MP4 and checks the four media and timing file hashes. The second additionally replays all seven cases, checks the live SQL response, displayed file order, scores and accepted worlds against the expected values, and compares 35 regions from the decoded clip to fresh browser output. It verifies caption text and timestamps, two painted lines per scene, the margins around the text, and the poster. The third command makes a new recording and replaces the local media and verification files. The [timeline](timeline.json) records the actual capture times. The [verification record](verification.json) contains the archived file IDs, masks, ranks and pixel differences for each scene.

The [exhibit's independent verifier](../exhibit/smoke.py) reconstructs the rational votes and enumerates all 216 query states. Run `python -B ../exhibit/smoke.py --verify` to check the underlying database answers separately from the rendered recording.
