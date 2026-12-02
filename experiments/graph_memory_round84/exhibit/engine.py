"""Live SQLite comparison of the round 84 tag codecs with an archived or constructed five."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"codec"))
import tagcodec as codec

ARCHIVE = json.loads((HERE.parents[1]/"graph_memory_round83/exhibit/source.json").read_text(encoding="utf-8"))
MODES = ("Xor", "Fixed5", "Adaptive", "Partial")
MODE_LABEL = {"Xor":"XOR","Fixed5":"Fixed 5","Adaptive":"Adaptive","Partial":"Partial word"}
MASK = (1<<52)-1
SOURCE_KEY = 12
SQL = "SELECT reply FROM posting WHERE source=? AND file=?"
ENGINEERED = (0x04107abc004a3,0x0f31400000143,0x4ca385fd56563,0x30123430320a3,0xe721aa87472e3)


def wide(local):
    digest = hashlib.sha256(f"r84/key/{ARCHIVE['session']}/{local}".encode()).digest()
    return int.from_bytes(digest[:7],"big")>>4


def address(word):
    return f"{word:013x}"


def parse(text):
    if not re.fullmatch(r"(?:0[xX])?[a-fA-F0-9]{1,13}", text):
        raise ValueError("Enter 1 to 13 hexadecimal digits, optionally prefixed with 0x.")
    return int(text,16)


def fixture(name):
    if name == "archive":
        return tuple(wide(w) for w in ARCHIVE["paths"]),[f"F{v}" for v in ARCHIVE["paths"]]
    if name == "collision":
        return ENGINEERED,[f"W{j+1}" for j in range(5)]
    raise ValueError("Unknown source.")


def target(name, probe, custom):
    words, _ = fixture(name)
    if custom is not None:
        return parse(custom),"custom","User-supplied 52-bit query."
    if probe == "hit":
        return words[2],probe,("Observed Cursor Read, step 96 (F32), with its ID mapped to 52 bits."
                              if name == "archive" else "Constructed query equal to source position 3.")
    if probe == "miss":
        return (wide(33) if name=="archive" else words[2]^1),probe,(
            "Observed Cursor Read, step 112 (F33), with its ID mapped to 52 bits."
            if name=="archive" else "Constructed query with a low bit absent from every tag.")
    if probe == "false":
        return words[2] ^ (1<<48),probe,"Constructed nonmember. Bit 48 of source position 3 was flipped."
    raise ValueError("Unknown probe.")


def depth(words):
    steps = []
    t = 5
    while True:
        largest = max(Counter(w & ((1<<t)-1) for w in words).values())
        required = t+1+(largest-1).bit_length()
        take = t < 8 and required <= 8
        steps.append({"bits":t,"largest":largest,"next_bits_needed":required,"take":take})
        if not take:
            return steps
        t+=1


def evaluate(method, words, q):
    code, replies = codec.encode(method,words)
    width, tags = codec.read_tags(method,code)
    matching = codec.candidates(method,code,q)
    db = sqlite3.connect(":memory:")
    try:
        db.execute("""CREATE TABLE posting(source INTEGER,file INTEGER,reply BLOB NOT NULL,
                   PRIMARY KEY(source,file)) WITHOUT ROWID""")
        db.executemany("INSERT INTO posting VALUES (?,?,?)",[(SOURCE_KEY,x,b) for x,b in zip(words,replies)])
        statements = []
        db.set_trace_callback(statements.append)
        row = db.execute(SQL,(SOURCE_KEY,q)).fetchone() if matching else None
        db.set_trace_callback(None)
    finally:
        db.close()
    blob = None if row is None else row[0]
    recovered = codec.recover(method,code,q,blob)
    if recovered != (words if q in words else ()) or len(statements) != bool(matching):
        raise RuntimeError("SQLite result disagrees with the immutable source")
    return {"method":method,"label":MODE_LABEL[method],"width":width,"tags":[format(t,"x") for t in tags],
            "matching":list(matching),"sketch_bytes":len(code),"sketch_hex":code.hex(),
            "sql":len(statements),"payload_bytes":len(blob or b""),"payload_hex":None if blob is None else blob.hex(),
            "status":"local" if not matching else "hit" if row else "absent",
            "model_bytes":16*len(statements)+len(blob or b""), "answer":[address(w) for w in recovered]}


def state(source="archive",probe="hit",custom=None):
    words, names = fixture(source)
    q,probe,origin = target(source,probe,custom)
    return {"source":source,"source_label":"Archived Cursor search" if source=="archive" else "Constructed tag collision",
            "probe":probe,"origin":origin,"query":address(q),"member":q in words,
            "words":[address(w) for w in words],"labels":names,"adaptive_steps":depth(words),
            "methods":[evaluate(m,words,q) for m in MODES],"sql_text":SQL,"sqlite":sqlite3.sqlite_version}

