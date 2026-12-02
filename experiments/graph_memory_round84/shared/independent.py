"""Independent reader of the R84 shared-cache image. No archive or encoder dependency."""
from operator import index

POLICIES = {
    "Fused", "LatestRaw", "Fixed4", "FullRawUnlimited",
    "RowRefWrite", "RawWrite", "RawFirstHit", "InternWrite", "InternFirstHit",
}


class Reader:
    def __init__(self, blob):
        self.blob = memoryview(blob).cast("B")
        self.pos = 0

    def take(self, n):
        end = self.pos + n
        if end > len(self.blob):
            raise ValueError("truncated cache image")
        part = self.blob[self.pos:end]
        self.pos = end
        return part

    def words(self, width):
        data = self.take((52 * width + 7) // 8)
        if width % 2 and data[-1] & 15:
            raise ValueError("nonzero trailing word padding")
        value = int.from_bytes(data, "big") >> (4 * (width % 2))
        mask = (1 << 52) - 1
        words = tuple((value >> (52 * i)) & mask for i in reversed(range(width)))
        if len(set(words)) != width:
            raise ValueError("repeated address within list or dictionary")
        return words

    def number(self):
        result = shift = 0
        while True:
            digit = self.take(1)[0]
            result |= (digit & 127) << shift
            if digit < 128:
                if shift and digit == 0:
                    raise ValueError("nonminimal ULEB128")
                return result
            shift += 7

    def directory(self, n, field_bits):
        used = n * field_bits
        packed = int.from_bytes(self.take((used + 7) // 8), "little")
        if packed >> used:
            raise ValueError("nonzero directory padding")
        mask = (1 << field_bits) - 1
        return [(packed >> (field_bits * i)) & mask for i in range(n)]


def decode_all(policy, widths, blob) -> tuple[tuple[int, ...] | None, ...]:
    """Return one immutable row or None per catalog entry; malformed images raise ValueError."""
    if policy not in POLICIES:
        raise ValueError("unknown physical cache policy")
    widths = tuple(map(index, widths))
    if any(w < 0 for w in widths):
        raise ValueError("negative source width")
    n = len(widths)
    if policy != "FullRawUnlimited" and len(blob) > 26 * n:
        raise ValueError("image exceeds 26 bytes per catalog entry")
    reader = Reader(blob)
    rows = [None] * n
    if policy in ("RawWrite", "RawFirstHit"):
        for i, present in enumerate(reader.directory(n, 1)):
            if present:
                rows[i] = reader.words(widths[i])
    elif policy in ("InternWrite", "InternFirstHit") and n:
        presence = reader.directory(n, 1)
        dictionary = reader.words(reader.number())
        used = set()
        for i, present in enumerate(presence):
            if present:
                codes = tuple(reader.number() for _ in range(widths[i]))
                if any(c >= len(dictionary) for c in codes) or len(set(codes)) != len(codes):
                    raise ValueError("invalid or duplicate dictionary index")
                used.update(codes)
                rows[i] = tuple(dictionary[c] for c in codes)
        if len(used) != len(dictionary):
            raise ValueError("dictionary contains unused entries")
    elif policy == "RowRefWrite":
        states = reader.directory(n, 2)
        latest_literal = {}
        for i, state in enumerate(states):
            if state == 1:
                row = reader.words(widths[i])
                if row in latest_literal:
                    raise ValueError("duplicate literal should refer to previous row")
                rows[i] = row
                latest_literal[row] = i
            elif state == 2:
                distance = reader.number()
                target = i - distance
                if not 0 <= target < i or states[target] != 1 or widths[target] != widths[i]:
                    raise ValueError("invalid backward reference")
                row = rows[target]
                if latest_literal[row] != target:
                    raise ValueError("reference is not to the most recent literal")
                rows[i] = row
            elif state == 3:
                raise ValueError("reserved row state")
    elif policy in ("Fixed4", "FullRawUnlimited"):
        for i, width in enumerate(widths):
            if width <= 4 or policy == "FullRawUnlimited":
                rows[i] = reader.words(width)
    elif policy == "LatestRaw" and n:
        width = widths[-1]
        if (52 * width + 7) // 8 <= 26 * n:
            rows[-1] = reader.words(width)
    # Fused and all zero-entry policies leave the image empty.
    if reader.pos != len(reader.blob):
        raise ValueError("trailing cache bytes")
    return tuple(rows)


def selftest():
    # Handmade odd/even word examples. Two dark nibbles between adjacent sources would be wrong.
    a = bytes.fromhex("0123456789abc0")
    b = bytes.fromhex("fedcba98765430")
    both = bytes.fromhex("0123456789abcfedcba9876543")
    first, second = (0x0123456789ABC,), (0xFEDCBA9876543,)
    for arm in POLICIES:
        assert decode_all(arm, [], b"") == ()
    for arm in ("RawWrite", "RawFirstHit"):
        assert decode_all(arm, [1, 0, 1], b"\x05" + a + b) == (first, None, second)
        assert decode_all(arm, [1] * 9, b"\x01\x01" + a + b) == (first, *(None,) * 7, second)
    for arm in ("InternWrite", "InternFirstHit"):
        assert decode_all(arm, [1, 1, 2], b"\x06\x02" + both + b"\x01\x00\x01") == (
            None, second, first + second)
        assert decode_all(arm, [0], b"\x01\x00") == ((),)
        # 129 entries from one accepted row; the last code occupies two bytes.
        dictionary = bytes.fromhex("".join(f"{i:013x}" for i in range(129)) + "0")
        image = b"\x01" + bytes(4) + b"\x81\x01" + dictionary + bytes(range(128)) + b"\x80\x01"
        assert decode_all(arm, [129] + [1]*39, image)[0] == tuple(range(129))
    assert decode_all("RowRefWrite", [1, 1, 1], b"\x19" + a + b"\x01" + b) == (first, first, second)
    assert decode_all("Fixed4", [1, 9, 0, 2], a + both) == (first, None, (), first + second)
    assert decode_all("FullRawUnlimited", [1, 1], a + b) == (first, second)
    assert decode_all("LatestRaw", [1, 1], b) == (None, second)
    assert decode_all("LatestRaw", [5], b"") == (None,)
    assert decode_all("LatestRaw", [1, 0], b"") == (None, ())
    assert decode_all("Fused", [4, 0], b"") == (None, None)
    duplicate = bytes.fromhex("0123456789abc0123456789abc")
    bad = [
        ("Fused", [1], b"\0"), ("Fixed4", [1], a[:-1]), ("LatestRaw", [1], b""),
        ("Fixed4", [1], a[:-1] + bytes([a[-1] + 1])), ("RawWrite", [1], b"\x80"),
        ("InternWrite", [1], b"\x01"), ("InternWrite", [1], b"\x01\x01" + a + b"\x01"),
        ("InternWrite", [0], b"\x01\x80\x00"), ("InternWrite", [0], b"\x01\x01" + a),
        ("InternWrite", [2], b"\x01\x02" + duplicate + b"\x00\x01"),
        ("RowRefWrite", [1], b"\x03"), ("RowRefWrite", [1], b"\x02\x01"),
        ("RowRefWrite", [1, 1], b"\x09" + a + b"\x00"),
        ("RowRefWrite", [1, 2], b"\x09" + a + b"\x01"),
        ("RowRefWrite", [1, 1, 1], b"\x29" + a + b"\x01\x01"),
    ]
    for policy, widths, image in bad:
        try:
            decode_all(policy, widths, image)
        except ValueError:
            continue
        raise AssertionError((policy, widths))
    print("Independent parser checked for nine policies and malformed binary records.")


if __name__ == "__main__":
    selftest()
