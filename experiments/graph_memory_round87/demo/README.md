# Agent Memory Replay

Extract the ZIP and run `python -B serve.py` in the extracted folder. Open **http://127.0.0.1:8757/** in a browser. Python 3.10+ and its standard SQLite library are sufficient. All data stay local. The exhibit serves 436 recorded sessions and 3,644 search decisions across two Cursor runs and two Claude Code runs.

Select a session, move to a completed search, and choose a ranking. The server replays earlier events into SQLite and runs the displayed query. Click a suggested file to inspect the ten contributions to its learned score. Reveal the following open to see where the observed file placed. Sessions and intervals without a qualifying event are retained.

Two guided examples use the same fitted weights. To replay a gained hit, open [session 013, search 5](http://127.0.0.1:8757/?session=246a7e6cf1699e52362a&step=5). File F15 is ranked twelfth by search history and third by learned history. To replay a lost hit, open [the contrasting session, search 2](http://127.0.0.1:8757/?session=2c6ec82159401365e031&step=2). Search ranks F15 third while learned history places it outside the five suggestions. Both examples were selected as illustrations after the full evaluation.

The learned ranker was fitted to four spring executions on 99 tasks and 75 projects. All exhibit sessions come from other projects. The ten coordinates describe the latest known search position and width, search frequency and recency, and previously confirmed opens. The score is a ranking score, so individual terms describe the fitted decision without a causal interpretation. File numbers are opaque local aliases. The outcome is a recorded action in a trace. The experiment measures agreement with that action.

Source trajectories: [spring training data](https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard-trajectories) and [July evaluation data](https://huggingface.co/datasets/ibragim-bad/swe_rebench_07_2026_trajectories). The packaged snapshot contains the anonymous search and read events and frozen weights needed to run offline.
