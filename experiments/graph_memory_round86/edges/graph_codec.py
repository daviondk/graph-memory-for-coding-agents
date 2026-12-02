"""An independently decodable, depth-limited reference graph over ordered source rows."""

from bisect import bisect_left
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R85 = HERE.parents[1] / "graph_memory_round85" / "hybrid"
sys.path.insert(0, str(R85))
from layout import Hybrid, InternPool, integer, previous, take

WINDOW = 8
DEPTH = 2


def common_positions(parent_positions, line):
    """LIS of the parent's positions, returned as (child position, parent position)."""
    entries = [(j, parent_positions[q]) for j, q in enumerate(line) if q in parent_positions]
    tails, ends, links = [], [], []
    for i, (_, pos) in enumerate(entries):
        k = bisect_left(tails, pos)
        links.append(ends[k-1] if k else -1)
        if k == len(tails):
            tails.append(pos)
            ends.append(i)
        else:
            tails[k] = pos
            ends[k] = i
    out = []
    i = ends[-1] if ends else -1
    while i >= 0:
        out.append(entries[i])
        i = links[i]
    return tuple(reversed(out))


def bitmap(indices, count):
    value = sum(1 << i for i in indices)
    return value.to_bytes((count+7)//8, "little")


def alternatives(prev_rows, prev_positions, child):
    options = []
    for pos in range(len(prev_rows)-1, max(-1, len(prev_rows)-WINDOW-1), -1):
        parent = prev_rows[pos]
        distance = len(prev_rows)-pos
        if parent == child:
            options.append((pos, distance, 1, b"", ()))
            continue
        limit = min(len(child), len(parent))
        pre = suf = 0
        while pre < limit and parent[pre] == child[pre]:
            pre += 1
        while pre + suf < limit and parent[-1-suf] == child[-1-suf]:
            suf += 1
        if pre+suf:
            options.append((pos, distance, 2, integer(pre)+integer(suf), child[pre:len(child)-suf]))
        shared = common_positions(prev_positions[pos], child)
        if shared:
            copied = {j for j, _ in shared}
            masks = bitmap([k for _, k in shared], len(parent)) + bitmap(copied, len(child))
            options.append((pos, distance, 3, masks, tuple(q for j,q in enumerate(child) if j not in copied)))
    return options


def derive_nodes(rows):
    parents, indices, nodes = [], [], []
    for key, line in rows:
        options = alternatives(parents, indices, line)
        nodes.append((key, line, options))
        parents.append(line)
        indices.append({word: j for j, word in enumerate(line)})
    return nodes


def word_bytes(line, rank, bits):
    if rank is None:
        return previous.raw(line)
    value = sum(rank[q] << (bits*j) for j,q in enumerate(line))
    return value.to_bytes((bits*len(line)+7)//8, "little")


def graph_image(nodes, dictionary):
    if dictionary is None:
        out = bytearray([4])
        rank, bits = None, 52
    else:
        out = bytearray(b"\x05" + integer(len(dictionary)) + previous.raw(dictionary))
        rank = {q:i for i,q in enumerate(dictionary)}
        bits = (len(dictionary)-1).bit_length()
    depths = []
    for key, line, options in nodes:
        literal_size = len(integer(4*key)) + (len(line)*bits+7)//8
        best_rank = (literal_size, 0, 0, 0)
        chosen = None
        for parent, dist, kind, meta, remaining in options:
            depth = depths[parent]+1
            if depth > DEPTH:
                continue
            size = len(integer(4*key+kind)) + len(integer(dist-1)) + len(meta) + (len(remaining)*bits+7)//8
            candidate = (size, depth, kind, dist)
            if candidate < best_rank:
                best_rank = candidate
                chosen = (dist, meta, remaining)
        _, depth, kind, _ = best_rank
        depths.append(depth)
        out += integer(4*key+kind)
        if chosen is None:
            out += word_bytes(line, rank, bits)
        else:
            dist, meta, remaining = chosen
            out += integer(dist-1) + meta + word_bytes(remaining, rank, bits)
    return bytes(out)


def get_literals(image, pos, n, dictionary):
    assert n >= 0
    bits = 52 if dictionary is None else (len(dictionary)-1).bit_length()
    end = pos + (n*bits+7)//8
    assert end <= len(image)
    if dictionary is None:
        return previous.unraw(image[pos:end], n), end
    value = int.from_bytes(image[pos:end], "little")
    assert value >> (n*bits) == 0
    mask = (1 << bits)-1
    return tuple(dictionary[(value >> (j*bits)) & mask] for j in range(n)), end


def decode_pool(image, widths):
    """Return full physical rows and one (operator, depth) record per graph node."""
    if not image or image[0] in (0, 1):
        plain = InternPool(128)
        plain.widths, plain.image = widths, image
        return plain.unpack(), []
    assert image[0] in (4, 5)
    pos, dictionary = 1, None
    if image[0] == 5:
        count, pos = take(image, pos)
        assert count > 0
        dictionary, pos = get_literals(image, pos, count, None)
        assert tuple(sorted(set(dictionary))) == dictionary
    decoded, keys, stats = [], [], []
    while pos < len(image):
        header, pos = take(image, pos)
        key, kind = divmod(header, 4)
        width = widths[key]
        depth = 0
        if kind == 0:
            row, pos = get_literals(image, pos, width, dictionary)
        else:
            gap, pos = take(image, pos)
            index = len(decoded)-1-gap
            assert 0 <= gap < WINDOW and index >= 0
            parent = decoded[index]
            depth = stats[index][1] + 1
            assert depth <= DEPTH
            if kind == 1:
                row = parent
            elif kind == 2:
                left, pos = take(image, pos)
                right, pos = take(image, pos)
                assert 0 < left+right <= min(len(parent), width)
                mid, pos = get_literals(image, pos, width-left-right, dictionary)
                row = parent[:left] + mid + parent[len(parent)-right:]
            else:
                psize, csize = (len(parent)+7)//8, (width+7)//8
                assert pos+psize+csize <= len(image)
                pm = int.from_bytes(image[pos:pos+psize], "little")
                cm = int.from_bytes(image[pos+psize:pos+psize+csize], "little")
                pos += psize+csize
                assert pm.bit_count() == cm.bit_count() > 0 and not(pm >> len(parent)) and not(cm >> width)
                copied = iter([q for j,q in enumerate(parent) if pm & 1 << j])
                literals, pos = get_literals(image, pos, width-cm.bit_count(), dictionary)
                missing = iter(literals)
                row = tuple(next(copied) if cm & 1 << j else next(missing) for j in range(width))
        assert len(row) == width
        keys.append(key)
        decoded.append(row)
        stats.append((kind, depth))
    assert pos == len(image) and len(set(keys)) == len(keys)
    return [(k,previous.raw(row)) for k,row in zip(keys,decoded)], stats


class GraphLRU(Hybrid):
    def pack(self, rows):
        if not rows:
            return b""
        plain = super().pack(rows)
        decoded = [(k,previous.unraw(body,self.widths[k])) for k, body in rows]
        nodes = derive_nodes(decoded)
        words = sorted({q for _,line in decoded for q in line})
        return min((plain, graph_image(nodes,None), graph_image(nodes,words)), key=len)

    def unpack(self):
        return decode_pool(self.image, self.widths)[0]


def cold(policy, data, widths, extra):
    """Decode and create a fresh query client from only bytes and the common catalog."""
    plan = GraphLRU("LRU") if policy == "GraphLRU" else Hybrid("LRU")
    plan.extra, plan.widths = extra, list(widths)
    plan.cap = extra + sum(min(26,(52*d+7)//8) for d in widths)
    if not data:
        assert not widths
        pool, offset = b"", 0
    elif data[0] == 3:
        size, start = take(data, 1)
        pool, offset = data[start:start+size], start+size
    elif data[0] == 2:
        pool, offset = b"", 1
    else:
        pool, offset = data, len(data)
    rows, stats = decode_pool(pool, widths)
    full = {k for k,_ in rows}
    pieces = []
    for k,d in enumerate(widths):
        if k in full:
            pieces.append(None)
        else:
            n = min(26,(52*d+7)//8)
            pieces.append(data[offset:offset+n])
            assert len(pieces[-1]) == n
            offset += n
    plan.image, plan.sketches = pool, pieces
    assert offset == len(data) and plan.serialize() == data and len(data) <= plan.cap
    return plan, stats
