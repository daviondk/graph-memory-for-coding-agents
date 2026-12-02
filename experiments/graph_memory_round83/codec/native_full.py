"""Verify exact native FullRaw answers in a fixed, zero-padded 26-byte slot."""
import argparse
import sys

from forecast import get, provenance, put, require, sources

CAP = 26


def encode(paths):
    buffer = bytearray()
    for x in paths:
        require(type(x) is int and x >= 0, "unsigned native identifier")
        while x >= 128:
            buffer.append((x & 127) | 128)
            x >>= 7
        buffer.append(x)
    used = len(buffer)
    require(used <= CAP, "native record exceeds byte budget")
    return bytes(buffer).ljust(CAP,b"\0"), used


def ask(slot,width,target):
    require(len(slot) == CAP, "fixed native slot")
    offset = 0
    words = []
    for _ in range(width):
        x = shift = 0
        while True:
            require(offset < CAP, "unterminated native word")
            byte = slot[offset]
            offset += 1
            x |= (byte & 127) << shift
            if byte < 128:
                break
            shift += 7
        words.append(x)
    require(not any(slot[offset:]), "nonempty padding")
    return tuple(words) if target in words else ()


def verify_full(verify):
    require(get("seal.json")["sources"] == sources(), "sealed source files")
    def forbid_sqlite(event, args):
        if event == "sqlite3.connect":
            raise RuntimeError("native FullRaw must serve without SQLite")
    sys.addaudithook(forbid_sqlite)
    result = {}
    for panel in ("CursorRead1","CursorRead2"):
        n = queries = positive = total = largest = widest = 0
        for sid,task,project,records in provenance.panel_sessions(panel):
            for record in records:
                slot, used = encode(record.paths)
                n += 1
                total += used
                largest = max(largest,used)
                widest = max(widest,len(record.paths))
                for _,q in record.queries:
                    queries += 1
                    expected = record.paths if q in record.paths else ()
                    require(ask(slot,len(record.paths),q) == expected, "native ordered answer")
                    positive += bool(expected)
        result[panel]=dict(sources=n,requests=queries,exact_answers=queries,positive=positive,
                           max_actual_bytes=largest,max_width=widest,native_packed_bytes=total,
                           reserved_bytes=n*CAP,slot_capacity=CAP,sqlite_connections=0)
    put("native-full.json",result,verify)
    print(result)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    verify_full(cli.parse_args().verify)
