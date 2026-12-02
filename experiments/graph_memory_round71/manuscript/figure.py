"""Build the manuscript figure from the release screenshot, cropping screen margins only."""
from pathlib import Path
from PIL import Image
HERE=Path(__file__).resolve().parent
CROP=(80,247,1141,901)
if __name__=="__main__":
    with Image.open(HERE.parent/"demo/preview.png") as screen:
        screen.convert("RGB").crop(CROP).save(HERE/"witness.png",optimize=True)
