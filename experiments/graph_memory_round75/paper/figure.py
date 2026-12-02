"""Crop both verified browser screenshots without changing their pixels."""
from pathlib import Path
from PIL import Image

HERE=Path(__file__).resolve().parent
R73=HERE.parents[1]/"graph_memory_round73"
FIGURES=[
    (R73/"service/service-desktop.png","interface.png",(76,138,1205,843)),
    (HERE.parent/"exhibit/guided-scene.png","guided.png",(82,102,1058,610)),
]
if __name__=="__main__":
    for path,name,box in FIGURES:
        with Image.open(path) as source:
            source.convert("RGB").crop(box).save(HERE/name,optimize=True)
