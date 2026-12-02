"""Encode a decision before observing the path at that call. Repeated paths are graded separately."""
from engine import Focus
from iofiles import HERE, digest, read, store


def replay(ep):
    actor = Focus()
    result = {}
    ix = 0
    last_completion = -1
    searches = ep["ss"]
    for start,end,path,kind in ep["rs"]:
        assert last_completion < start
        while ix<len(searches) and searches[ix][0]<start:
            actor.search(searches[ix][1])
            ix += 1
        snapshot = actor.state()
        if actor.current is not None:
            result[str(start)] = actor.forecast(snapshot)
        actor.observe(path,snapshot)
        last_completion = end
    return result


if __name__ == "__main__":
    bank = read(HERE / "streams.json.gz")
    forecasts = {panel:{sid:replay(ep) for sid,ep in traces.items()} for panel,traces in bank.items()}
    store(HERE / "predictions.json.gz",forecasts)
    names = ["PROTOCOL_RU.md","MIMO_METADATA_RU.md","iofiles.py","extract_streams.py","engine.py","forecast.py","source.json","streams.json.gz","predictions.json.gz"]
    store(HERE / "prediction-seal.json",{n:digest(HERE/n) for n in names})
    print({panel:sum(map(len,rows.values())) for panel,rows in forecasts.items()})
