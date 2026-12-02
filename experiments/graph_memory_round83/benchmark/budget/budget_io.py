from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path.insert(0, str(PARENT))
import common


def read(name):
    return common.read(f"budget/{name}")


def store(name, value, verify):
    common.store(f"budget/{name}", value, verify)


def check_sources():
    for name, value in read("sources.json")["files"].items():
        if common.filehash(PARENT / name) != value:
            raise ValueError(f"{name} differs from the preregistered source")

