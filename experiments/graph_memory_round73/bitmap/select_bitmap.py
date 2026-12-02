from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"position"))
from panel import policies,read,save,windows


def select():
    old = {r["task"] for r in read(HERE.parent/"position/timing-panel.json.gz")}
    cells = defaultdict(dict)
    for w in windows():
        if w["task"] in old:
            continue
        for mode, fixed, groups in policies(w):
            g = len(groups)
            if g < 2:
                continue
            band = "2-4" if g < 5 else "5-8" if g < 9 else "9-15"
            key = sha256(f"R73-bitmap|{w['run']}|{mode}|{w['session']}|{w['stop']}".encode()).hexdigest()
            cell = cells[(w["run"],mode,band)]
            if w["task"] not in cell or key < cell[w["task"]]["key"]:
                cell[w["task"]]=dict(key=key,run=w["run"],mode=mode,session=w["session"],task=w["task"],
                    stop=w["stop"],events=w["events"],fixed=fixed,groups=groups,band=band)
    return [r for _,c in sorted(cells.items()) for r in sorted(c.values(),key=lambda v:v["key"])[:3]]


if __name__=="__main__":
    r=select()
    save(HERE/"roster.json.gz",r,"--verify" in sys.argv)
    print(len(r),len({x['task'] for x in r}))
