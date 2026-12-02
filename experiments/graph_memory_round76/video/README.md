# Interactive replay of agent memory

Open [walkthrough.mp4](walkthrough.mp4) for the captioned English exhibition video. The first 41 seconds reproduce the narrated SQLite walkthrough. The last 20 seconds show a real browser session on the [offline price explorer](../scale/demo/index.html) with English on-screen captions. An [SRT copy](captions.srt) is included.

| Playback | Interaction |
| --- | --- |
| 0:00–0:41 | Withdraw E1 then E2 in SQLite and follow F8 from rank 8 through rank 6 to rank 2. |
| 0:41–0:46 | Select the fewest groups. Four groups contain 59 file mentions, moving F09 from rank 15 to rank 2. |
| 0:46–0:51 | Select the fewest mentions. Five groups contain 42 mentions, with F09 still second. |
| 0:51–1:01 | Raise the group price from 16 to 17 per single mention. At equality the four-group witness wins the tie. |

The file is an H.264/AAC MP4, 1280 × 816, 61.12 seconds, 1,381,268 bytes. The official call encourages a video up to five minutes and 50 MB. [Conference call](https://icde2027.github.io/cf-demonstrations.html)

Run `python -B record.py --verify` to decode the entire file, check format and size, replay the controls in a real browser, and compare the numerals and rank text in each encoded scene against the corresponding browser state. The verifier also checks frames from the four SQLite scenes against the previous recording. Running `python -B record.py` records a fresh price-explorer segment; action timings depend on the machine. Dependencies are Playwright with its recording binary and Edge, Chrome or bundled Chromium, Pillow, FFmpeg with libass, and ffprobe. [Verification receipt](verification.json) · [Measured chapter times](timeline.json) · [Prior narrated source](../../graph_memory_round75/exhibit/video/)
