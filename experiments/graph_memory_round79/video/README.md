# Which file could be second?

[Watch the captioned demonstration](walkthrough.mp4). Four scenes follow one target file through a recorded six-search window. The video is an actual browser capture of the local SQLite exhibit, with English captions and no audio track. It runs for 23.76 seconds at 1120 × 854 pixels, H.264, and occupies 507,279 bytes. [Four decoded frames](frames.jpg) · [Caption transcript](captions.srt) · [Try the exhibit](../exhibit/README.md) · [Working paper](../paper/paper.pdf)

1. Select the historical target. With all five groups retained, another file ranks second. The target ranks second in 8 of 32 possible settings.
2. Clear G2. SQLite keeps the same leader and places the target second. The output map still covers all 32 settings.
3. Switch from one target to all 32 files. The three physical plans build the same complete maps. On-screen measurements come from this live recording.
4. Inspect the target in the full batch. Its corresponding row reports eight qualifying worlds and confirms membership in the selected world.

From this directory, `python -B record.py --quick` decodes the complete MP4 with FFmpeg, checks the stream metadata and validates the checksums for the captions, timeline, MP4 and contact sheet. `python -B record.py --verify` also opens the actual four scenes on a new local server. It checks group selections, file IDs, ranking, batch size and the eight-world count against the DOM, then compares cropped UI regions from fresh browser captures to the decoded mid-scene frames. The frame sheet uses those same four real video frames. [Verification receipt](verification.json) · [Timeline](timeline.json)

To record a new run, use `python -B record.py` with FFmpeg, ffprobe, Playwright, Chromium, Pillow and psutil installed. Set `PAPER_CHROMIUM` to an installed browser binary when needed. Temporary browser video and encoding files are created beside the script and removed after verification. Live timings and therefore exact MP4 bytes change on each new recording.
