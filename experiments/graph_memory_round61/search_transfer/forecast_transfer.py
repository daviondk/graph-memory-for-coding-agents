"""Generate all pre-turn forecasts using the already implemented source policies."""
import argparse
from bind import HERE, digest, read, encode
from forecast import run


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true")
    args=ap.parse_args()
    traces=read(HERE/"events.json.gz")
    forecasts=run(traces)
    predictions=encode("predictions.json.gz",forecasts)
    release=HERE.parent/"search_memory"
    source_seal=read(release/"predictions-seal.json")
    assert all(digest(release/f)==source_seal[f] for f in ("forecast.py","project.py","common.py","PROTOCOL.md"))
    from hashlib import sha256
    seal=dict(protocol=digest(HERE/"PROTOCOL_RU.md"),cohort=digest(HERE/"cohort.json"),
              events=digest(HERE/"events.json.gz"),predictions=sha256(predictions).hexdigest(),
              forecasting_code=source_seal["forecast.py"],source_projection=digest(HERE/"projection.json"))
    if args.verify:
        assert read(HERE/"predictions.json.gz")==forecasts and read(HERE/"forecast-seal.json")==seal
    else:
        (HERE/"predictions.json.gz").write_bytes(predictions)
        (HERE/"forecast-seal.json").write_bytes(encode("forecast-seal.json",seal))
    print(len(forecasts),seal["predictions"])
