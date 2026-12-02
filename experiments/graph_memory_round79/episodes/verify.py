"""Reproduce the sealed forecast, file-set scores and stratified uncertainty without network."""
import argparse
from grade import evaluate

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="verify local artifacts without collecting new data")
    cli.parse_args()
    evaluate(True)
