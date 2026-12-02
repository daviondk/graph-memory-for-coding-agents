# A growing memory and a three-way conflict

[Watch the captioned walkthrough](walkthrough.mp4). The 32.72-second H.264 video records actual browser interactions with the local read-only SQLite exhibit. It is 1280 × 816, 936 650 bytes, with English captions and no audio track. [Transcript](captions.srt) · [Run the interactive exhibit](../exhibit/README.md)

The first three scenes follow the changing minimum withdrawal price for F5 as new searches arrive. The last three scenes show an infeasible triple and two different minimum changes to the visitor’s selection. Releasing G5 restores second place for 16 mentions. Releasing G1 restores it for 18.

`python -B record.py --verify` decodes the entire MP4, checks its metadata and digests, repeats the six browser interactions against a fresh SQLite archive, checks the exact file and rank in the DOM, and compares decoded frames with fresh browser captures. A clean recording uses `python -B record.py` and refreshes the video, captions and receipts. Playback timing can vary on a new recording. Requires Playwright/Chromium, Pillow, FFmpeg and ffprobe. [Chapter times](timeline.json) · [Verification](verification.json)
