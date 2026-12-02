"""Crop the shipped browser screenshot to the panel containing both conditional witnesses."""
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
with Image.open(HERE.parent / "demo/preview.png") as screen:
    assert screen.size == (1360, 900)
    screen.crop((100, 397, 680, 720)).convert("RGB").save(HERE / "witness.png", optimize=True)
