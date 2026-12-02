"""Reproduce the numeric, offline checks; optionally repeat the pinned source extraction."""
import argparse

from extract_actions import inputs
from forecast_actions import freeze
from grade_actions import evaluate


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--upstream",action="store_true",help="Stream both author objects and compare their projections.")
    args=cli.parse_args()
    if args.upstream:
        inputs(True)
    freeze(True)
    evaluate(True)
