# Historical search memory in 30 seconds

[Watch the captioned English video](walkthrough.mp4). Six frames of the live browser exhibit follow three authentic openings from two anonymized Cursor sessions. The viewer can inspect the complete lists, the physical SQLite BLOB and the decision to use an archive. The selected examples show a query-result cache missing a different file from a familiar search, a dictionary evicting an older search, and the complete session fitting in 287 bytes. [Run these cases locally](../exhibit/README.md)

The H.264 MP4 has 300 frames at 10 fps and occupies 672 040 bytes. Use `python -B walkthrough.py --verify` to repeat all six browser interactions, match their SQL receipts, decode the video and check each captured scene and English caption against the current exhibit. The check uses Playwright, Microsoft Edge, Pillow, NumPy, FFmpeg and ffprobe. SHA-256: `6cc906b7dd1ed98d6b47a02c851f44263394b8d9d9b8c1a56b916cc3a01a4857`.
