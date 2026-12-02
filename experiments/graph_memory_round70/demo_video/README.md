# Pinned search evidence in 46 seconds

[Play the walkthrough](walkthrough.mp4) · [English captions](captions.srt) · [Open the offline demonstration](../demo/pinned-reachability.html)

The video follows one recorded SWEContextBench episode with E52 and E61 pinned. **Replay best** returns F1 in third place and **Replay worst** moves it to eighth with E70 and E73 also retained. Manually withdrawing E70 returns F1 to third while E73 stays active. The final scene selects F12 under the same pins. Even at its worst it ranks second, so it is guaranteed a top-three position. Every action was applied to the released HTML in offline Chrome.

| Start | Action |
|---|---|
| 0:00 | Select the recorded episode and identify both mandatory searches |
| 0:09 | Replay F1's best mask |
| 0:18 | Replay F1's worst mask |
| 0:26 | Uncheck E70 and keep E73 |
| 0:36 | Replay F12's worst mask |

The MP4 is 46.44 seconds and 1,042,696 bytes, with H.264 video at 1280 × 816, 25 frames per second, English AAC narration and burned-in captions. All five captured screen states were checked against the real controls, and ffmpeg decoded the complete release. The decoded steady frame and speech waveform of each scene were compared with newly generated references. No off-page network requests were made. [Verification receipt](verification.json) · [Scene script](scenes.json) · [Technical checks for the underlying demo](../demo/README.md)

Reproduce on Windows with Python, Playwright, Chrome, ffmpeg and the Microsoft Zira Desktop voice. Run `python -B record_demo.py` from this directory to rebuild, or `python -B record_demo.py --verify` to validate the existing recording. Recording reuses the repository's [R68 encoding and verification pipeline](../../graph_memory_round68/walkthrough/record_demo.py). Movie SHA-256 is `b1c0a7d63c0ba754f95cc9a5a3812c020ab265044d65c23294ccd97ea648305f`.
