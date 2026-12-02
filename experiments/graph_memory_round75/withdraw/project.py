"""Project the same benign, causally eligible history as R74; never load target patch fields."""
import argparse
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R74 = HERE.parents[1] / "graph_memory_round74"
sys.path.insert(0, str(R74 / "holdout"))
from run import BASE, SOTA, extract, feedback, first_user, get_roster, pl
from replay import WORDS


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def save(path, data, verify):
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    if verify:
        assert gzip.decompress(path.read_bytes()) == raw, path.name
    else:
        path.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))


def project(base):
    sys.path[:0] = [str(SOTA / "prior_files"), str(SOTA / "vibe_memory"), str(base / "scripts")]
    from policy import valid
    history, _ = get_roster(base)
    folder = R74 / "official"
    use = {iid for _, iid, state in read(folder/"history-ledger.json.gz")["rows"] if state=="submitted"}
    published = {r["id"]:r for r in read(folder/"predictions.json.gz")["rows"]}
    assert len(published)==111 and len(use)==2305 and set(published).isdisjoint(use)
    table = pl.read_parquet(base/"benchmark/test.parquet", columns=["instance_id","repo","problem_statement"])
    prompts = {iid: frozenset(WORDS.findall(s.lower())[:80]) for iid, _, s in table.iter_rows() if published[iid]["status"]=="ok"}
    rows = []
    for repo, group in sorted(history.items()):
        targets = sorted(iid for iid, _, _ in table.iter_rows() if published[iid]["repo"] == repo and iid in prompts)
        if not targets:
            continue
        records = []
        for pr, iid, path, _, _phase in group:
            if iid not in use:
                continue
            source = base / "benchmark" / path
            user, ok = first_user(source)
            assert ok == "ok"
            words, ok = extract(user)
            assert ok == "ok"
            paths, status = feedback(source, valid)
            assert status == "submitted" and paths
            records.append((pr, frozenset(words), paths))
        for iid in targets:
            q = prompts[iid]
            num = int(iid.rsplit("-",1)[1])
            past = [r for r in records if r[0] < num]
            names = sorted({p for _,_,edited in past for p in edited})
            indexes = {p:j for j,p in enumerate(names)}
            pseudonyms = [sha256(p.encode()).hexdigest()[:16] for p in names]
            assert len(pseudonyms)==len(set(pseudonyms)) and sorted(pseudonyms)==published[iid]["pool"]
            events = []
            for pr, terms, edits in past:
                jaccard = Fraction(len(q & terms),len(q | terms))
                events.append([pr,[jaccard.numerator,jaccard.denominator], [indexes[p] for p in edits]])
            rows.append({"id":iid,"paths":pseudonyms,"events":events})
    assert len(rows)==len(prompts)==109
    return sorted(rows, key=lambda row: row["id"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base",type=Path, default=BASE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    snapshots=project(args.base)
    save(HERE/"snapshots.json.gz",snapshots,args.verify)
    print("Projected",len(snapshots),"queries,",sum(len(v["events"]) for v in snapshots),"historical sources")
