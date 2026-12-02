# Replaying two sources of file navigation memory

[Watch the 99-second demonstration](walkthrough.mp4) · [English captions](captions.srt) · [Interactive release used in the recording](https://github.com/daviondk/graph-memory-for-coding-agents/tree/42c36866ae647d71f56acd945eff9c47f49bdc82/experiments/graph_memory_round67/demo)

A visitor replays the choice an agent faced before its next recorded file open. The same import switch changes Hit@3 in opposite directions on two disjoint issue panels. A separate Astropy example shows which information a stored answer must retain to reproduce a later query.

| Time | Recorded interaction |
|---|---|
| 0:00 | Use completed searches on the earlier panel. Hit@3 is 94/179. |
| 0:12 | Enable observed imports. Hit@3 rises to 99/179. |
| 0:23 | Switch to the held-out panel. The same rule obtains 101/175. |
| 0:34 | Reveal the subsequent Django open. The PostgreSQL client ranks fourth. |
| 0:46 | Remove imports. The file moves to second place and the panel reaches 105/175. |
| 0:59 | Inspect 300 stored forecast versions over 2,481 steps in 107 traces. |
| 1:13 | Ask the saved combined answer to reproduce an imports-only query. It returns baseline positions [1, 2, 3]. |
| 1:27 | Read the alternative channel record. The original [1, 9, 14] is recovered. |

The two panel summaries count observed file opens. They measure navigation prediction. The storage demonstration evaluates exact reconstruction of a query about a previous forecast.

## Reproduce the recording

From this directory, `python -B record_demo.py` opens the pinned release in local Microsoft Edge and exercises the controls. It checks the visible top five paths and target ranks against the full-pool Python evaluation, then renders the eight scenes with Windows English narration and captions. `python -B record_demo.py --verify` independently replays the interactions and validates the existing MP4. Requirements are Python, Playwright, Microsoft Edge, Pillow, NumPy, Windows Segoe UI and Zira voices, FFmpeg and ffprobe. The recorder imports the project's shared media implementation from round 55.

The delivered file contains 2,475 video frames, 1280 × 816 H.264 and mono AAC. It is 4,468,345 bytes and has SHA-256 `82302e302deaa8305e6b8eccb8c8531ee2fcc7bc920888935219659593407911`. Its complete decoding and all eight audiovisual checkpoints passed twice. Browser replay made no off-origin requests. [Verification receipt](verification.json) · [Recording script](record_demo.py) · [Narration and chapters](scenes.json)
