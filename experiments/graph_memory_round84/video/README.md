# Position archive walkthrough

[Watch the 24-second English walkthrough](walkthrough.mp4). The clip shows a recorded Cursor hit and miss, a constructed tag false positive, and a switch to a source whose five addresses share a tag. It includes the SQLite statement, returned bytes and Adaptive's change from eight tag bits to five.

The MP4 contains six four-second views captured from the [working exhibit](../exhibit/README.md) after real browser actions, with burned-in English captions. It has no audio. The frames are 1280 × 896, encoded as H.264 at 10 fps. File size is 708,573 bytes.

Run `python -B record.py --verify` to decode all 240 frames and compare six sample frames with a fresh browser replay. The check validates the displayed SQL receipts against the codec, the entire image in RGB and 36 regions at full luminance resolution. It requires Playwright, Microsoft Edge, Pillow, NumPy, FFmpeg and ffprobe. Use `--channel ""` for bundled Chromium. To record a separate copy, run `python -B record.py --record --out another.mp4`.

SHA-256: `413db9242aab5c39a3b5ca7390dd9612669566c9cb0bcb05485ff4a2c20508b4`.
