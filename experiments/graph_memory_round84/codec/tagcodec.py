"""A 208-bit client sketch for five distinct 52-bit IDs, with a query-dependent reply."""
from collections import Counter

WIDTH = 52
COUNT = 5
CAPACITY = 26
MODES = ("Xor", "Fixed5", "Adaptive", "Fixed8", "Partial")
PARTIAL_WIDTHS = (42, 42, 42, 41, 41)


def mask(n):
    return (1 << n) - 1


class Writer:
    def __init__(self):
        self.value = 0
        self.nbits = 0

    def put(self, value, nbits):
        if not 0 <= value <= mask(nbits):
            raise ValueError("field exceeds its width")
        self.value |= value << self.nbits
        self.nbits += nbits

    def blob(self):
        return self.value.to_bytes((self.nbits + 7) // 8, "little")


class Reader:
    def __init__(self, blob):
        self.value = int.from_bytes(blob, "little")
        self.nbits = 8 * len(blob)

    def take(self, nbits):
        if nbits > self.nbits:
            raise ValueError("truncated packed field")
        result = self.value & mask(nbits)
        self.value >>= nbits
        self.nbits -= nbits
        return result


def initial(mode):
    return {"Xor": 0, "Fixed5": 5, "Adaptive": 5, "Fixed8": 8}[mode]


def extend(t, tags):
    largest_group = max(Counter(tags).values())
    return t + 1 + (largest_group - 1).bit_length() <= 8


def state(mode, code):
    if len(code) != CAPACITY:
        raise ValueError("expected exactly 26 bytes")
    reader = Reader(code)
    if mode == "Partial":
        tags = tuple(reader.take(n) for n in PARTIAL_WIDTHS)
        return PARTIAL_WIDTHS, tags, reader
    t = initial(mode)
    tags = [reader.take(t) for _ in range(COUNT)]
    while mode == "Adaptive" and extend(t, tags):
        for j in range(COUNT):
            tags[j] |= reader.take(1) << t
        t += 1
    return t, tuple(tags), reader


def read_tags(mode, code):
    width, tags, _ = state(mode, code)
    return width, tags


def positions(width, tags, q):
    widths = width if isinstance(width, tuple) else (width,) * COUNT
    return tuple(i for i, (n, tag) in enumerate(zip(widths, tags)) if (q & mask(n)) == tag)


def candidates(mode, code, q):
    if not 0 <= q <= mask(WIDTH):
        raise ValueError("query outside 52-bit alphabet")
    width, tags = read_tags(mode, code)
    return positions(width, tags, q)


def encode(mode, words):
    if len(words) != COUNT or len(set(words)) != COUNT or any(not 0 <= x <= mask(WIDTH) for x in words):
        raise ValueError("expected five distinct 52-bit IDs")
    out = Writer()
    if mode == "Partial":
        width = PARTIAL_WIDTHS
        tags = tuple(x & mask(n) for x, n in zip(words, width))
        for tag, n in zip(tags, width):
            out.put(tag, n)
    else:
        width = initial(mode)
        tags = [x & mask(width) for x in words]
        for tag in tags:
            out.put(tag, width)
        while mode == "Adaptive" and extend(width, tags):
            for j, x in enumerate(words):
                bit = (x >> width) & 1
                out.put(bit, 1)
                tags[j] |= bit << width
            width += 1
        high = [x >> width for x in words]
        delta = [y ^ high[0] for y in high[1:]]
        for value in delta[:-1]:
            out.put(value, WIDTH - width)
        out.put(delta[-1] >> width, WIDTH - 2 * width)
        missing = delta[-1] & mask(width)
    if out.nbits != CAPACITY * 8:
        raise ArithmeticError("incorrect client allocation")
    replies = []
    for j, q in enumerate(words):
        possible = positions(width, tags, q)
        reply = Writer()
        reply.put(possible.index(j), (len(possible) - 1).bit_length())
        if mode == "Partial":
            for i, (x, n) in enumerate(zip(words, width)):
                if i != j:
                    reply.put(x >> n, WIDTH - n)
        else:
            reply.put(missing, width)
        payload = reply.blob()
        if mode in ("Xor", "Fixed5", "Adaptive") and len(payload) != 1:
            raise ArithmeticError("reply exceeded single byte")
        replies.append(payload)
    return out.blob(), tuple(replies)


def recover(mode, code, q, payload):
    if payload is None:
        return ()
    width, tags, reader = state(mode, code)
    possible = positions(width, tags, q)
    if not possible:
        raise ValueError("positive response to a locally rejected query")
    reply = Reader(payload)
    idx = reply.take((len(possible) - 1).bit_length())
    if idx >= len(possible):
        raise ValueError("invalid candidate ordinal")
    j = possible[idx]
    if mode == "Partial":
        words = tuple(q if i == j else (reply.take(WIDTH - n) << n) | tags[i]
                      for i, n in enumerate(width))
    else:
        deltas = [0] + [reader.take(WIDTH - width) for _ in range(COUNT - 2)]
        deltas.append((reader.take(WIDTH - 2 * width) << width) | reply.take(width))
        anchor = (q >> width) ^ deltas[j]
        words = tuple(((anchor ^ d) << width) | tag for d, tag in zip(deltas, tags))
    if reader.nbits or reply.value or reply.nbits >= 8 or words[j] != q:
        raise ValueError("invalid packed state or response")
    return words
