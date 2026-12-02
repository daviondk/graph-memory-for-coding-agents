"""Distinguish read-first states and minimize the exact finite machine for small alphabets."""
from collections import deque
from itertools import permutations
from math import perm
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "focus"))
from bounded import Shared
sys.path.insert(0, str(HERE.parent / "pinned"))
from data import save


def transition(key, action, k):
    reads, pending = key
    kind, address = action
    cache = Shared(k)
    cache.rs, cache.ss = list(reads), list(pending)
    if kind == "read":
        cache.opened(address)
    else:
        cache.search([address])
    return tuple(cache.rs), tuple(cache.ss)


def answer(key, k):
    reads, pending = key
    return (reads[1:] + pending)[:k]


def check(n, k):
    population = range(n)
    actions = [(kind, p) for kind in ("read", "search") for p in population]
    unseen = deque([((), ())])
    transitions = {}
    while unseen:
        state = unseen.popleft()
        if state in transitions:
            continue
        row = tuple(transition(state, act, k) for act in actions)
        transitions[state] = row
        unseen.extend(other for other in row if other not in transitions)
    states = sorted(key for key in transitions if key[0])
    number = {key: i for i, key in enumerate(states)}
    rows = [tuple(number[v] for v in transitions[key]) for key in states]
    outputs = [answer(state, k) for state in states]
    symbols = {label: i for i, label in enumerate(sorted(set(outputs)))}
    partition = [symbols[label] for label in outputs]
    sizes = [len(set(partition))]
    while True:
        groups = {}
        updated = []
        for i, row in enumerate(rows):
            key = partition[i], tuple(partition[j] for j in row)
            updated.append(groups.setdefault(key, len(groups)))
        if len(groups) == sizes[-1]:
            break
        partition = updated
        sizes.append(len(groups))

    signatures = set()
    for seq in permutations(population, k+1):
        key = seq, ()
        assert key in number
        first = answer(key, k)
        after = answer(transition(key, ("read", first[0]), k), k)
        assert (after[0],) + first == seq
        signatures.add((first, after))
    assert len(signatures) == perm(n, k+1) <= sizes[-1] <= len(states)
    exact = sum(length * perm(n, length) for length in range(1, k+2))
    assert len(states) == exact
    if n >= k+2:
        assert sizes[-1] == exact
    else:
        assert n == k+1 and sizes[-1] < exact
    return dict(n=n, k=k, saturated_distinguishable=len(signatures), reachable_after_first_read=len(states),
                observation_classes=sizes, minimal_states=sizes[-1], bits=(sizes[-1]-1).bit_length())


if __name__ == "__main__":
    stats = [check(n, k) for n, k in ((3, 1), (4, 2), (5, 2), (5, 3), (6, 3))]
    examples = []
    for n in (256, 65536, 2**64):
        lower = perm(n, 4)
        total = sum(length * perm(n, length) for length in range(1, 5))
        examples.append(dict(n=n, k=3, read_only_states=lower, read_only_bits=(lower-1).bit_length(),
                             exact_states=total, exact_bits=(total-1).bit_length()))
    result = dict(finite=stats, boundary=[check(2, 1), check(3, 2), check(4, 3)], larger_universes=examples)
    save(HERE / "results.json", result, "--verify" in sys.argv)
    print(result)
