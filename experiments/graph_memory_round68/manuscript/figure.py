"""Extract one contiguous, unscaled viewport from the checked offline browser capture."""
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
with Image.open(HERE.parent / "demo" / "preview.png") as screen:
    assert screen.size == (1430, 920)
    screen.crop((130, 260, 1300, 631)).save(HERE / "withdrawal.png", optimize=True)
