"""Cold shortest withdrawals using a minimum-union pair of higher-ranked files."""
from collections import deque
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
COLD = HERE.parent / "cold"
sys.path.insert(0,str(COLD))
from plans import World, query as original


def pick_pair(state, ahead, active, stats=None):
    """Keep up to two representatives per incidence mask in current rank order."""
    candidates = []
    counts = {}
    for file in ahead:
        sources = state.movable[file] & active
        count = counts.get(sources,0)
        if count < 2:
            candidates.append((file,sources))
            counts[sources] = count+1
    best_cost = state.g+1
    pairs = 0
    for i, (left, first) in enumerate(candidates):
        for j in range(i+1,len(candidates)):
            right, second = candidates[j]
            merged = first | second
            pairs += 1
            cost = merged.bit_count()
            if cost < best_cost:
                chosen = (left,right,merged)
                best_cost = cost
                if cost == 0:
                    break
        if best_cost == 0:
            break
    if stats is not None:
        stats["pair_choices"] += 1
        stats["pairs_checked"] += pairs
        leader_cost = ((state.movable[ahead[0]]|state.movable[ahead[1]]) & active).bit_count()
        stats["narrower_choices"] += best_cost < leader_cost
        stats["empty_choices"] += best_cost == 0
        stats["outgoing_edges_saved_at_choice"] += leader_cost-best_cost
    return chosen


def search(state, stats=None, check_pair=None):
    queue = deque([0])
    seen = bytearray(state.all+1)
    seen[0] = 1
    while queue:
        dropped = queue.popleft()
        state.move(dropped)
        if stats is not None:
            stats["tested"] += 1
        key = state.keys[state.p]
        if not key:
            continue
        ahead = [file for file,value in enumerate(state.keys) if value > key]
        if len(ahead) == 1:
            return dropped
        active = state.all ^ dropped
        if ahead:
            ahead.sort(key=state.keys.__getitem__,reverse=True)
            pair = pick_pair(state,ahead,active,stats)
            if check_pair:
                check_pair(state,ahead,active,pair)
            allowed = pair[2]
        else:
            allowed = state.movable[state.p] & active
        while allowed:
            bit = allowed & -allowed
            allowed ^= bit
            child = dropped | bit
            if not seen[child]:
                seen[child] = 1
                queue.append(child)
    return None


def query(events, fixed, groups, target, method, stats=None, check_pair=None):
    if method != "min_pair":
        return original(events,fixed,groups,target,method,stats)
    state = World(events,fixed,groups,target)
    if state.second():
        if stats is not None: stats["already_second"] = 1
        return 0
    if state.impossible():
        if stats is not None: stats["elementary_impossible"] = 1
        return None
    return search(state,stats,check_pair)
