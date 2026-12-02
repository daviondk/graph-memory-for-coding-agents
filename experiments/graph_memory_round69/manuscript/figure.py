"""Crop the actual running demonstration without modifying its observations."""
from pathlib import Path
from PIL import Image

HERE=Path(__file__).resolve().parent
with Image.open(HERE.parent/"demo/preview.png") as original:
    assert original.size==(1360,880)
    original.crop((115,348,1245,777)).convert("RGB").save(HERE/"witness.png",optimize=True)
