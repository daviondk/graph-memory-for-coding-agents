"""Causal multi-source routing and exact client codecs. No archive queries in this module."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "codec"))
import tagcodec as tc

PLANS = ("Fused", "Xor", "Adaptive", "UniformParts")


def raw(words):
    digits = "".join(f"{word:013x}" for word in words)
    return bytes.fromhex(digits + ("0" if len(digits) % 2 else ""))


def unraw(blob, width):
    assert len(blob) == (52 * width + 7) // 8
    digits = blob.hex()
    return tuple(int(digits[i:i + 13], 16) for i in range(0, 13 * width, 13))


def widths(d):
    extra = 208 % d
    return tuple(208 // d + int(i < extra) for i in range(d))


def uniform_tags(code, d):
    splits = widths(d)
    reader = tc.Reader(code)
    tags = tuple(reader.take(n) for n in splits)
    assert reader.nbits == 0
    return splits, tags


def matching(splits, tags, q):
    return [i for i, (n, v) in enumerate(zip(splits, tags)) if (q & tc.mask(n)) == v]


def uniform_encode(words, replies):
    splits = widths(len(words))
    packed = tc.Writer()
    tags = []
    for word, n in zip(words, splits):
        tags.append(word & tc.mask(n))
        packed.put(tags[-1], n)
    assert packed.nbits == 208
    values = []
    if replies:
        for i, q in enumerate(words):
            possible = matching(splits, tags, q)
            answer = tc.Writer()
            answer.put(possible.index(i), (len(possible) - 1).bit_length())
            for j, (word, n) in enumerate(zip(words, splits)):
                if j != i:
                    answer.put(word >> n, 52 - n)
            values.append(answer.blob())
    return packed.blob(), values


def uniform_decode(code, d, q, payload):
    splits, tags = uniform_tags(code, d)
    possible = matching(splits, tags, q)
    reader = tc.Reader(payload)
    slot = possible[reader.take((len(possible) - 1).bit_length())]
    words = tuple(q if i == slot else (reader.take(52 - n) << n) | tags[i]
                  for i, n in enumerate(splits))
    assert reader.value == 0 and reader.nbits < 8
    return words


class Client:
    def __init__(self, mode):
        self.mode = mode
        self.widths = []
        self.codes = []
        self.small = []
        self.filtered = []
        self.unfiltered = 0

    def write(self, words, replies=False):
        d = len(words)
        i = len(self.widths)
        code, responses = b"", []
        if self.mode != "Fused":
            if d <= 4:
                self.small.append(i)
                code = raw(words)
            elif self.mode == "UniformParts":
                self.filtered.append(i)
                code, responses = uniform_encode(words, replies)
            elif d == 5:
                self.filtered.append(i)
                code, all_responses = tc.encode(self.mode, words)
                if replies:
                    responses = all_responses
            else:
                self.unfiltered += 1
        self.codes.append(code)
        self.widths.append(d)
        assert len(code) <= 26
        return responses

    def route(self, q):
        stats = Counter()
        if self.mode == "Fused":
            return True, stats
        if self.unfiltered:
            stats["mandatory_wide_queries"] += 1
            return True, stats
        if self.mode == "Xor":
            return bool(self.filtered), stats
        for i in self.filtered:
            d, code = self.widths[i], self.codes[i]
            stats["filter_sources"] += 1
            stats["filter_positions"] += d
            if self.mode == "Adaptive":
                candidates = tc.candidates("Adaptive", code, q)
            else:
                splits, tags = uniform_tags(code, d)
                candidates = matching(splits, tags, q)
            if candidates:
                return True, stats
        return False, stats

    def local(self, q, stats):
        matches = {}
        for i in self.small:
            d = self.widths[i]
            words = unraw(self.codes[i], d)
            stats["raw_sources"] += 1
            stats["raw_words_unpacked"] += d
            if q in words:
                matches[i] = words
        return matches

    def decode(self, i, q, payload):
        d = self.widths[i]
        if self.mode == "Fused" or (d > 5 and self.mode != "UniformParts"):
            return unraw(payload, d)
        if self.mode == "UniformParts":
            return uniform_decode(self.codes[i], d, q, payload)
        return tc.recover(self.mode, self.codes[i], q, payload)
