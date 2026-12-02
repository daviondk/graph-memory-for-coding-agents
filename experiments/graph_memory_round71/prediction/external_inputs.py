"""Adapt the public run-3 event bank. A search becomes available at its end."""
from predict import HERE, read


def normalized():
    bank = read(HERE.parent / "next_read_external/episodes.json.gz")
    return {
        session: dict(unit=row["task"], repo=row["project"],
                      reads=[(s, e, path, ok) for s, e, ok, path in row["reads"]],
                      searches=sorted((end, paths) for _, end, _, paths in row["search"]))
        for session, row in bank.items()
    }
