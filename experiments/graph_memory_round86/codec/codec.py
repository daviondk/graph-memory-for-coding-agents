"""An online whole-row LRU with five fully paid, independently decodable formats."""

from pathlib import Path
import sys
import zlib

HERE = Path(__file__).resolve().parent
HYBRID = HERE.parents[1] / "graph_memory_round85" / "hybrid"
sys.path.insert(0, str(HYBRID))
from layout import InternPool, integer, previous, take

FORMATS = ("packed", "dictionary", "deflate_packed", "deflate_dictionary", "deflate_aligned")


def deflate(data):
    stream = zlib.compressobj(9, zlib.DEFLATED, -15)
    return stream.compress(data) + stream.flush()


def inflate(data):
    stream = zlib.decompressobj(-15)
    result = stream.decompress(data) + stream.flush()
    if not stream.eof or stream.unused_data or stream.unconsumed_tail:
        raise ValueError("invalid DEFLATE block")
    return result


def formats(rows, widths):
    """Emit the registered candidate bytes in tie-break order. Rows are in LRU order."""
    decoded = [(key, previous.unraw(body, widths[key])) for key, body in rows]
    packed_rows = b"".join(integer(key) + body for key, body in rows)
    words = sorted({word for _, line in decoded for word in line})
    rank = {word: i for i, word in enumerate(words)}
    bits = (len(words) - 1).bit_length()
    dictionary = bytearray(integer(len(words)) + previous.raw(words))
    aligned = bytearray()
    for key, line in decoded:
        encoded = sum(rank[word] << (j * bits) for j, word in enumerate(line))
        dictionary += integer(key) + encoded.to_bytes((len(line) * bits + 7) // 8, "little")
        aligned += integer(key)
        for word in line:
            aligned += word.to_bytes(7, "little")
    return (b"\x00" + packed_rows, b"\x01" + dictionary,
            b"\x02" + deflate(packed_rows), b"\x03" + deflate(dictionary),
            b"\x04" + deflate(aligned))


def decode(image, widths):
    if not image:
        return []
    mode = image[0]
    if mode >= len(FORMATS):
        raise ValueError("unknown image type")
    data = inflate(image[1:]) if mode >= 2 else image[1:]
    if mode == 4:
        rows, offset = [], 0
        while offset < len(data):
            key, offset = take(data, offset)
            end = offset + 7 * widths[key]
            if end > len(data):
                raise ValueError("truncated aligned row")
            words = [int.from_bytes(data[i:i+7], "little") for i in range(offset, end, 7)]
            if any(word.bit_length() > 52 for word in words):
                raise ValueError("file IDs must fit 52 bits")
            rows.append((key, previous.raw(words)))
            offset = end
        return rows
    # The paid payload, after optional decompression, has the established R85 format.
    basic = InternPool(128)
    basic.image = bytes([mode % 2]) + data
    basic.widths = widths
    return basic.unpack()


class DeflateLRU(InternPool):
    def pack(self, rows):
        if not rows:
            return b""
        return min(formats(rows, self.widths), key=len)

    def unpack(self):
        return decode(self.image, self.widths)

    def read(self, q, archive):
        # Keep InternPool admission and RawPool query semantics, replacing only the codec.
        if len(self.unpack()) == len(self.widths):
            self.metrics["all_resident_reads"] += 1
        from row_storage import RawPool
        return RawPool.read(self, q, archive)
