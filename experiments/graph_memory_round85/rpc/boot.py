"""Load the exact local R85 implementations and trace selection."""
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"hybrid_time"))
import bench as timing
from routes import previous
ARMS=timing.ARMS
bank=timing.bank
make=timing.make

