"""Pinned remote Parquet, bounded in-memory ranges, no local source cache."""
from concurrent.futures import ThreadPoolExecutor
import io
import time

import pyarrow.parquet as pq
import requests

REPO = "nebius/SWE-rebench-leaderboard-trajectories"
REV = "ed7fa382d5a6bbdd1524a0fde184f76fc88982e8"
HOST = "https://huggingface.co"
META = ["trajectory_id", "instance_id", "repo", "scaffold", "model", "run_index"]


def files(panel):
    uri = f"{HOST}/api/datasets/{REPO}/tree/{REV}/data/{panel}"
    resp = requests.get(uri, timeout=30)
    resp.raise_for_status()
    return sorted([(v["path"], v["lfs"]["size"], v["lfs"]["oid"])
                   for v in resp.json() if v["path"].endswith(".parquet")])


class Shard(io.RawIOBase):
    """Arrow reads the footer and selected column chunks through this seekable file."""
    def __init__(self, spec):
        self.name, self.size, self.digest = spec
        self.http = requests.Session()
        self.pos = self.start = 0
        self.cache = b""

    def close(self):
        self.http.close()
        super().close()

    def seekable(self):
        return True

    def readable(self):
        return True

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + offset
        if self.pos < 0:
            raise ValueError("negative seek")
        return self.pos

    def tell(self):
        return self.pos

    def fetch(self, lo, hi):
        uri = f"{HOST}/datasets/{REPO}/resolve/{REV}/{self.name}?r85={lo}-{hi}"
        for attempt in range(4):
            try:
                headers = {"Range": f"bytes={lo}-{hi}", "Accept-Encoding": "identity"}
                with self.http.get(uri, headers=headers, stream=True, timeout=(15, 60)) as response:
                    response.raise_for_status()
                    if response.status_code != 206 or response.headers.get("Content-Range") != f"bytes {lo}-{hi}/{self.size}":
                        raise ValueError("bad pinned byte-range response")
                    data = response.raw.read(hi-lo+2)
                    if len(data) != hi-lo+1:
                        raise OSError("incomplete range")
                    return data
            except (OSError, requests.RequestException):
                if attempt == 3:
                    raise
                time.sleep(1+attempt)

    def read(self, length=-1):
        end = self.size if length < 0 else min(self.size, self.pos+length)
        if self.pos >= end:
            return b""
        if self.pos < self.start or end > self.start+len(self.cache):
            self.start = self.pos
            self.cache = self.fetch(self.pos, max(end, min(self.pos+131072, self.size))-1)
        data = self.cache[self.pos-self.start:end-self.start]
        self.pos = end
        return data


def metadata(spec, columns):
    with Shard(spec) as source:
        pf = pq.ParquetFile(source, pre_buffer=False)
        rows = []
        for i in range(pf.num_row_groups):
            rows.extend(pf.read_row_group(i, columns=columns, use_threads=False).to_pylist())
        return rows


def catalog(specs, columns):
    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(lambda spec: metadata(spec, columns), specs))


def selected(spec, wanted):
    """Read the selected trajectory column chunks; never request the patch column."""
    with Shard(spec) as source:
        pf = pq.ParquetFile(source, pre_buffer=False)
        offset = 0
        for i in range(pf.num_row_groups):
            n = pf.metadata.row_group(i).num_rows
            take = [j for j in wanted if offset <= j < offset+n]
            if take:
                position = offset
                keep = set(take)
                for batch in pf.iter_batches(batch_size=4,row_groups=[i],columns=["trajectory"],
                                             use_threads=False):
                    for j in range(batch.num_rows):
                        if position+j in keep:
                            yield wanted[position+j], batch.column(0)[j].as_py()
                    position += batch.num_rows
                if position != offset+n:
                    raise ValueError("truncated row group")
            offset += n
