"""Independent byte/provenance checks with rational scoring and an instrumented SQLite connection."""
from collections import Counter, defaultdict
from contextlib import closing
from fractions import Fraction
import gzip
import json
from pathlib import Path
import tempfile

from physical import PLANS, create, execute, open_read, pack
from study import HERE, load, save


def decode(data):
    h, size = data[:2]
    cursor = 2
    widths = []
    for _ in range(h):
        widths.append(int.from_bytes(data[cursor:cursor + 2], "little"))
        cursor += 2
    rows = []
    for width in widths:
        out = []
        for _ in range(width):
            out.append(int.from_bytes(data[cursor:cursor + size], "little"))
            cursor += size
        rows.append(tuple(out))
    assert cursor == len(data)
    return rows


def rank(rows):
    decayed = defaultdict(Fraction)
    unweighted = defaultdict(Fraction)
    timestamps = {}
    for age,row in enumerate(rows):
        for pos,f in enumerate(row):
            decayed[f] += Fraction(1, (1 << age) * len(row))
            unweighted[f] += Fraction(1, len(row))
            timestamps.setdefault(f,(age,pos))
    return sorted(decayed,key=lambda f: (-decayed[f],-unweighted[f],timestamps[f],f))


class Observed:
    def __init__(self, value, count):
        self.value = value
        self.count = count

    def fetchone(self):
        ans = self.value.fetchone()
        v = ans[0]
        if isinstance(v, bytes):
            self.count["payload_bytes"] += len(v)
        else:
            assert isinstance(v, int)
            self.count["rowid"] += 1
        return ans

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.value.close()

    def read(self, n=-1):
        block = self.value.read(n)
        self.count["reads"] += 1
        self.count["payload_bytes"] += len(block)
        return block


class MeasuredConnection:
    def __init__(self, db):
        self.db = db
        self.count = Counter()

    def execute(self, *args):
        self.count["select"] += 1
        return Observed(self.db.execute(*args),self.count)

    def blobopen(self, *args, **kwargs):
        self.count["blobopen"] += 1
        return Observed(self.db.blobopen(*args, **kwargs),self.count)


def run(verify):
    source = load()
    evidence=json.loads(gzip.decompress((HERE/"logical.json.gz").read_bytes()))
    counter = Counter()
    unique = set()
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".sqlite-audit-") as temp:
        path=Path(temp)/"history.sqlite"
        info=create(path,source)
        with closing(open_read(path)) as db:
            for op,(rec,frozen) in enumerate(zip(source,evidence,strict=True),1):
                panel,key,history,_,official=rec
                slot,data = db.execute("SELECT a.slot,s.payload FROM action a JOIN snapshot s ON s.id=a.slot WHERE a.id=?",(op,)).fetchone()
                rows=decode(data)
                assert rows==list(reversed(history))
                unique.add((panel,key[0],slot))
                direct=rank(rows)
                assert direct[:3]==frozen["expected"]
                for k in (1,3):
                    for mode in PLANS:
                        tracer=MeasuredConnection(db)
                        ans,n,tie=execute(tracer,op,k,mode)
                        assert ans==tuple(direct[:k])
                        prior=frozen["plans"][str(k)][mode]
                        for name in ("payload_bytes","rowid","select","reads","blobopen"):
                            assert tracer.count[name]==prior.get(name,0)
                        assert n==prior["decoded_rows"] and int(tie)==prior["tie"]
                        counter["sqlite_queries"]+=1
                counter["prefixes"]+=1
                counter["archived_targets"]+=official
                counter["empty_prefixes"]+=not rows
    assert len(unique)==info["snapshots"]
    for rows in [[], [(255,)], [(256,65535)], [(65536,2**32-1)], [(2**32,2**63+1)]]:
        assert list(reversed(rows))==decode(pack(rows))
    answer=dict(counter, unique_slots=info["snapshots"],all_byte_widths_roundtrip=True)
    save("audit.json",answer,verify)
    print(answer)


if __name__=="__main__":
    import sys
    run("--verify" in sys.argv)

