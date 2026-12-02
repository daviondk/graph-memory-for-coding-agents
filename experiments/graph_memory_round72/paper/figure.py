from pathlib import Path
from PIL import Image

HERE=Path(__file__).resolve().parent
CROP=(128,145,1153,452)

if __name__=="__main__":
    with Image.open(HERE.parent/"demo/preview-desktop.png") as original:
        original.convert("RGB").crop(CROP).save(HERE/"interface.png",optimize=True)
