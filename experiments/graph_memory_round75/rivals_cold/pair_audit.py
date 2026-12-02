"""Exhaust every assignment of two optional source masks to five higher-ranked files."""
from itertools import product
from types import SimpleNamespace

from measure import check_pair
from search import pick_pair


if __name__ == "__main__":
    checked=0
    for supports in product(range(4),repeat=5):
        state=SimpleNamespace(g=2,movable=[*supports,0],keys=[6,5,4,3,2,1],p=5)
        for active in range(4):
            ahead=list(range(5))
            check_pair(state,ahead,active,pick_pair(state,ahead,active))
            checked+=1
    assert checked==4096
    print(checked,"exact pair choices including coincident and empty masks")
