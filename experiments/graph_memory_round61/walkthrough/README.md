# When to query the graph again

[Play the 58-second English walkthrough](walkthrough.mp4) · [English captions](captions.srt) · [Open the interactive inspector](../frontier_cache/demo-en.html)

The video follows three recorded TOML Kit queries from the SQLite and TCP experiment. It shows when the client's eighth-ranked file outranks every omitted file, how a tie can be resolved by file ID, and when a competing file forces the client to ask the server again. A slider lets the viewer change one priority while the original byte count stays visible. In the recorded refresh, six request bytes and 24 response bytes crossed the connection. The inspector replays those observations offline. No live language model or networked graph service runs during the recording. [Recorded examples](../frontier_cache/examples.json) · [Experimental setup](../frontier_cache/TRANSFER_PROTOCOL.md)

| Start | Scene |
|---|---|
| 0:00 | Inspecting a recorded run |
| 0:13 | A strict score bound |
| 0:24 | Breaking a tie |
| 0:34 | Changing the priority |
| 0:47 | A recorded server request |

The MP4 contains 1,459 H.264 frames at 25 fps, 1280 × 816 pixels, English on-screen captions and mono AAC narration. Its duration is 58.36 seconds and its size is 1,376,121 bytes. Verification repeats the interactions in offline Microsoft Edge, decodes the complete video and checks the decoded image and audio of each scene against a new screen capture and local synthesis. [Verification results](verification.json) · [Script and narration](scenes.json)

With Windows, Microsoft Edge, Playwright, Microsoft Zira Desktop, FFmpeg, Pillow and NumPy, run `python -B record_demo.py --verify` from this directory. Use `python -B record_demo.py` to rebuild the video and captions. [Recorder](record_demo.py)
