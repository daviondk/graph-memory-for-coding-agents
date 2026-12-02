# Why F8 reaches second place

The 41.04-second [walkthrough](walkthrough.mp4) records the local SQLite archive in a desktop browser. It includes English narration and burned-in captions, with a separate [SRT file](captions.srt). The MP4 contains 1,026 H.264 frames at 1280 × 816 and 25 fps, plus mono AAC audio. Its size is **687,023 bytes**. SHA-256 is `b3c46bf6454c573e827e661bc563a6f0808613607711ee66393e8fb710be799c`.

Starting with three retained searches, F8 ranks eighth. Removing E1 makes F3 the leader and puts F8 sixth. E2 supports F3, so removing E2 leaves only pinned E3. Its stored order puts F7 first and F8 second. F8's score remains 1/5 throughout. The three recorded masks are 7, 6 and 4.

Run `python -B record_demo.py --verify` to replay the interactions, check every displayed ranking against the archived oracle, decode the complete MP4 and compare individual video and audio segments. Running without the flag creates the recording. The script reuses the repository's existing R68/R55 caption and speech pipeline, Windows English speech, Playwright, Edge and FFmpeg. It connects only to the loopback exhibit and starts a disposable archive server if needed. [Verification receipt](verification.json)
