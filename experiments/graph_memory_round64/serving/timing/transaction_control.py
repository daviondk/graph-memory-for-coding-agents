"""Run the same timer under an explicit snapshot transaction on every mode connection."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile

import timing


def observed_default(scope):
    """Check the primary timer's default connection state on a tiny controlled index."""
    f=scope/"probe.sqlite"
    timing.service.old.construct(f,[("toy",2,["a","b"])])
    status={}
    for arm in timing.ARMS:
        with closing(sqlite3.connect(f,cached_statements=512)) as db:
            before=db.in_transaction
            timing.service.prepare(db,arm+"-lazy",{(1,1)})
            prepared=db.in_transaction
            assert timing.api(arm,db)(["a"],["b"])=={"b":1}
            status[arm]={"initial":before,"after_prepare":prepared,"after_warmed_request":db.in_transaction}
    return status


def record(output):
    output.mkdir(exist_ok=True,parents=True)
    evidence=output/"transactions.json"
    if evidence.exists():
        raise FileExistsError(evidence)
    base_prepare=timing.service.prepare
    original_group=timing.measure_group
    active={}
    check_counts=Counter()
    def prepare(db,arm,shapes):
        assert not db.in_transaction
        db.execute("BEGIN")
        assert db.in_transaction
        value=base_prepare(db,arm,shapes)
        assert db.in_transaction
        active[arm.removesuffix("-lazy")]=db
        check_counts["connections_held_after_prepare"]+=1
        return value
    def measure(queries,functions,rng):
        assert set(active)==set(timing.ARMS) and all(db.in_transaction for db in active.values())
        value=original_group(queries,functions,rng)
        assert all(db.in_transaction for db in active.values())
        check_counts["verified_groups"]+=1
        return value
    with tempfile.TemporaryDirectory(dir=output) as temp:
        default=observed_default(Path(temp))
    assert {k:v["after_warmed_request"] for k,v in default.items()}==dict(json=False,bind=False,temp=True)
    timing.service.prepare=prepare
    timing.measure_group=measure
    try:
        f=timing.record(output)
    finally:
        timing.service.prepare=base_prepare
        timing.measure_group=original_group
    assert check_counts==dict(connections_held_after_prepare=654,verified_groups=506)
    checks=dict(default_state_probed=default,common_begin=check_counts,
                normalization="BEGIN before prepare, checked on each connection and around each measured group.",
                control_protocol_sha256=sha256((timing.HERE/"TRANSACTION_CONTROL.md").read_bytes()).hexdigest(),
                wrapper_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                measurements_sha256=sha256(f.read_bytes()).hexdigest())
    evidence.write_bytes((json.dumps(checks,indent=2,sort_keys=True)+"\n").encode())
    print(f,check_counts)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    record(cli.parse_args().out)
