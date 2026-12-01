"""Within-read ablation: keep the actual hybrid resident set, then withhold its XOR."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import gzip
import json

from fault_reader import FaultReader, R60, split, reconcile
from run_coverage import Hot, possible_losses, BlockStore, prepare, load, identifiers
from lazy_reader import varints

HERE = Path(__file__).resolve().parent


class Explain(FaultReader):
    def recover(self, record, present):
        fields, exceptions = split(record, self.width)
        known = present.union(exceptions)
        with_xor, deficit = super().recover(record, present)
        with_count, _ = reconcile([fields[0]], known, self.store.next_id)
        cost = len(varints(self.oracle))
        self.witness = dict(deficit=deficit, local_count=with_count is not None, local_xor=with_xor is not None,
                            full_sql_payload=cost, count=fields[0], xor=fields[1], union_size=len(known))
        if with_xor is not None and with_count is None:
            self.detail = dict(self.witness, resident=sorted(present), exceptions=list(exceptions),
                               union=sorted(known), exact=list(with_xor),
                               decoded=next(iter(set(with_xor)-known)))
        return with_xor, deficit


def replay():
    raw = load(HERE/"runs.json.gz")
    checks = []
    example = None
    with TemporaryDirectory(dir=HERE) as tmp:
        for repo, stream in load(R60/"panel/events.json.gz").items():
            reference = raw["cases"]["r60/B/"+repo]["logs"]
            ops, _ = prepare(stream, "B")
            ids = iter(identifiers(stream, "B"))
            cut = sum(op[0]=="w" for op in ops) // 2
            suppressed = {j for j in range(len(stream)) if sha256(f"R61/{repo}/{j}".encode()).digest()[0] < 128}
            path = Path(tmp)/"source.sqlite"
            db = BlockStore(path, "filelist", True)
            h = None
            gold = defaultdict(list)
            num = 0
            for op in ops:
                if db.next_id == cut and h is None:
                    db.close()
                    db = BlockStore(path, "filelist")
                    hot = Hot()
                    h = Explain(db, hot, 1024, "hybrid", suppressed)
                if op[0] == "w":
                    _, j, rev, files = op
                    assert db.append(j, rev, files)
                    for f in files:
                        gold[f].append(j)
                    if h is not None:
                        old = possible_losses(hot, files)
                        hot.append(j, files)
                        h.after_committed(j, files, [(i,old[i]) for i in sorted(old) if i not in hot.live])
                    continue
                t, sha, name = next(ids)
                if h is None:
                    continue
                _, f, tie, prior, expected = op
                h.oracle = gold[f]
                h.witness = h.detail = None
                rank, st = h.read(f,tie,prior)
                base = reference[num]["arms"]["1024/half/hybrid"]
                assert rank == expected and [st[k] for k in raw["fields"]] == base
                num += 1
                if h.witness is None:
                    continue
                row = dict(repo=repo,t=t,anchor=f,prefix=db.next_id,**h.witness)
                checks.append(row)
                if h.detail is not None:
                    item = dict(repo=repo,t=t,sha=sha,path=name,prefix=db.next_id,**h.detail)
                    if example is None or item["full_sql_payload"] > example["full_sql_payload"]:
                        example = item
            assert len(reference) == num and next(ids,None) is None
            db.close()
            path.unlink()
    return checks, example


def summarize(rows, example):
    c = Counter()
    for r in rows:
        c["opportunities"] += 1
        c["count_certificates"] += r["local_count"]
        c["xor_certificates"] += r["local_xor"]
        if r["local_xor"] and not r["local_count"]:
            c["posting_bytes_avoided_same_state"] += r["full_sql_payload"]
    assert sorted(set(example["union"]).union([example["decoded"]])) == example["exact"]
    assert len(example["exact"]) == example["count"]
    return dict(counters=dict(c), largest_avoided_read=example)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    rows, example=replay()
    result=summarize(rows,example)
    fp=HERE/"within-read.json.gz"
    stat=HERE/"within-read-summary.json"
    if args.verify:
        assert rows == load(fp) and result == load(stat)
    else:
        fp.write_bytes(gzip.compress(json.dumps(rows,sort_keys=True,separators=(",",":")).encode(),mtime=0))
        stat.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(result["counters"])
