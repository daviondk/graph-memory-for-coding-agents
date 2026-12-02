"""Evaluate the frozen follow-up with the same author functions and native test transport as R79."""
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import score
from revise import ARMS,read,write
parent_read=score.read
score.HERE=HERE
score.ARMS=ARMS
score.read=lambda f:parent_read(f) if f=="selection.json" else read(f)
score.write=write
if __name__=="__main__":
    score.run()
