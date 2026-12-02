"""Verify optional online reconstruction using JSON's array representation at both ends."""
import argparse
import json

import prepare_transfer
from transfer_io import HERE, read, require


def compare(name, produced, verify):
    require(verify, "online audit only")
    # Parquet LFS triples are Python tuples before serialization and JSON arrays after it.
    require(read(HERE/name)==json.loads(json.dumps(produced)),f"source divergence in {name}")


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage",choices=["catalog","inputs"])
    args = cli.parse_args()
    prepare_transfer.save = compare
    (prepare_transfer.manifest if args.stage=="catalog" else prepare_transfer.prepare)(True)
