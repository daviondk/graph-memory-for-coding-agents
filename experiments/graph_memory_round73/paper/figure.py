"""Reproduce the cropped, unaltered two-column service screenshot."""
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
CROP = (76, 138, 1205, 843)

if __name__ == "__main__":
    with Image.open(HERE.parent / "service/service-desktop.png") as source:
        source.convert("RGB").crop(CROP).save(HERE / "interface.png", optimize=True)
