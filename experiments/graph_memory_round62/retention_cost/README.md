# Retention cost of file-level co-change memory

[Registered protocol](PROTOCOL_RU.md) · [Russian results report](REPORT_RU.md) · [All measured SQLite reads and writes](operations.json.gz) · [Per-project and pooled measurements](results.json)

From this directory, the commands below re-run the SQLite experiment on fresh local databases and independently re-evaluate the saved receipt. Both checks are offline and preserve existing outputs.

```powershell
python -B run.py --verify
python -B verify.py
```

Running `python -B run.py` serializes a fresh result and compressed log. The complete checkout provides the original five Git projections and the previously recorded rankings. The code creates and removes temporary databases inside this directory, commits once per transition, and uses 4 KiB pages, a rollback journal and synchronous=OFF. Measurements concern SQL-visible work and final closed file sizes. The original process used Python 3.14.4 and SQLite 3.50.4. For table-page accounting, a build with dbstat support is required. The runner tries the Python SQLite extension first and falls back to the read-only SQLite CLI on PATH if needed (3.50.6 in the recorded run). The result JSON includes the SHA-256 values of its two primary input archives. These observations are descriptive for the five projects already evaluated for ranking quality.

The physical replay uses the same canonical gap-varint packing for event bodies, history postings and recent-priority data. The independent Python auditor calculates encoded lengths from integer bit lengths and reconstructs expired references directly from the chronological events. Query B provides one path of the current commit. Under this conditional task the new measurement checks existing rankings and measures their database costs. It does not evaluate issue resolution.
