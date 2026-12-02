# Source-withdrawal replay and certificates

[Watch the English walkthrough](walkthrough.mp4) · [English captions](captions.srt) · [Open the interactive demo locally](../explain/INTERFACE.md)

The 64.2-second recording uses the working SQLite-backed application. Five scenes cover the 308-session catalog, a grouped F4 replay from fourth to second, the 7,104 assignments placing F40 second, a minimal four-lock certificate versus fourteen greedy locks, and the one-change witness obtained by withdrawing E11. The reference solver's first witness changes ten groups. The F-numbers are actual display aliases in the two selected sessions.

The picture is H.264 at 1280 × 816 and 25 fps. English narration is mono AAC at 22.05 kHz. A fresh replay verified every recorded state, decoded the complete MP4, compared a frame from each scene with the rendered application, and correlated each audio segment with a newly synthesized utterance. The minimum per-scene audio correlation was 0.99998. [Verification receipt](verification.json) · [Scripted narration](scenes.json)

To repeat the check on Windows with the published project checkout, Playwright/Edge, FFmpeg and the Microsoft Zira Desktop voice, run in this directory:

```powershell
python -B record_demo.py --verify
```

Running without `--verify` creates a new recording and subtitles. The program opens its own temporary loopback HTTP server, so port 8766 is available for the interactive viewer. Intermediate browser captures, waveforms and the transient archive are removed after the run. [Capture script](record_demo.py)
