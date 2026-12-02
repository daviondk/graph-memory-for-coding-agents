"""An address sketch and a bounded positive response for every width d >= 5."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "codec"))
import tagcodec as tc

BITS = 52
BUDGET = 208


def budget(d, extra):
    """Integer bytes allowed per positive tuple, rounded at the source boundary."""
    if d < 5 or extra not in (0, 1):
        raise ValueError("expected d >= 5 and a zero- or one-byte supplement")
    return ((d - 5) * BITS + (d - 1).bit_length() + 7) // 8 + extra


def start(d, extra):
    capacity = 8 * budget(d, extra) - BITS * (d - 5)
    return min(BITS, BUDGET // d, capacity - (d - 1).bit_length())


def extend(tags, t, d, cap):
    if (t + 1) * d > BUDGET or t + 1 > BITS:
        return False
    largest = max(Counter(tags).values())
    return BITS * (d - 5) + t + 1 + (largest - 1).bit_length() <= cap


def sketch(words, extra):
    d = len(words)
    if len(set(words)) != d or any(not 0 <= x < (1 << BITS) for x in words):
        raise ValueError("expected distinct unsigned 52-bit IDs")
    cap = 8 * budget(d, extra)
    t = start(d, extra)
    tags = [x & tc.mask(t) for x in words]
    code = tc.Writer()
    for tag in tags:
        code.put(tag, t)
    while extend(tags, t, d, cap):
        for i, x in enumerate(words):
            bit = (x >> t) & 1
            tags[i] |= bit << t
            code.put(bit, 1)
        t += 1
    deltas = tc.Writer()
    for x in words[1:]:
        deltas.put((x ^ words[0]) >> t, BITS - t)
    keep = BUDGET - code.nbits
    code.put(deltas.value & tc.mask(keep), keep)
    missing = deltas.value >> keep
    count = deltas.nbits - keep
    assert code.nbits == BUDGET and count == BITS * (d - 5) + t
    return code.blob(), (t, tags, missing, count)


def inspect(code, d, extra):
    if len(code) * 8 != BUDGET:
        raise ValueError("incorrect sketch length")
    bits = tc.Reader(code)
    t = start(d, extra)
    cap = 8 * budget(d, extra)
    tags = [bits.take(t) for _ in range(d)]
    while extend(tags, t, d, cap):
        for i in range(d):
            tags[i] |= bits.take(1) << t
        t += 1
    return t, tags, bits


def reply(state, j):
    t, tags, missing, count = state
    matched = [i for i, tag in enumerate(tags) if tag == tags[j]]
    out = tc.Writer()
    out.put(matched.index(j), (len(matched) - 1).bit_length())
    out.put(missing, count)
    return out.blob()


def recover(code, d, q, payload, extra):
    t, tags, saved = inspect(code, d, extra)
    possible = [i for i, tag in enumerate(tags) if tag == (q & tc.mask(t))]
    if not possible:
        raise ValueError("positive response to an impossible query")
    bits = tc.Reader(payload)
    idx = bits.take((len(possible) - 1).bit_length())
    if idx >= len(possible):
        raise ValueError("invalid ordinal")
    chosen = possible[idx]
    count = BITS * (d - 5) + t
    deltas = saved.value | (bits.take(count) << saved.nbits)
    if bits.value or bits.nbits >= 8 or len(payload) > budget(d, extra):
        raise ValueError("invalid response padding or length")
    n = BITS - t
    fields = [0] + [(deltas >> (i * n)) & tc.mask(n) for i in range(d - 1)]
    anchor = (q >> t) ^ fields[chosen]
    return tuple(((anchor ^ field) << t) | tag for field, tag in zip(fields, tags))

