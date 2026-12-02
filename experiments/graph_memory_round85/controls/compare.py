"""Replay a dynamically maintained query result and a fully paid interned archive."""
import argparse
from collections import Counter
import gzip
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"placement"))
from row_storage import RawPool
from study import interval
from cache import Cache, decode_memo, encode_memo, integer, take
from routes import Client, compact, inputs, previous
from server import Server
import transfer_io


class Maintained(Cache):
    def __init__(self):
        super().__init__("QueryMemo",128)

    def write(self, words):
        key = len(self.client.widths)
        response = self.client.write(words,replies=True)
        if len(words) > 4:
            entries = []
            for q, rows in decode_memo(self.meta):
                self.metrics["tested_keys"] += 1
                if q in words:
                    rows = rows + [(key,response[words.index(q)])]
                    self.metrics["appended_rows"] += 1
                entry = (q,rows)
                if len(encode_memo([entry])) <= self.budget:
                    entries.append(entry)
                else:
                    self.metrics["oversize_after_write"] += 1
            while len(encode_memo(entries)) > self.budget:
                self.metrics["evicted_on_write"] += 1
                entries.pop(0)
            self.update_meta(encode_memo(entries))
        self.observe_size()


class InternPool(RawPool):
    def pack(self, rows):
        if not rows:
            return b""
        raw = b"\x00" + b"".join(integer(k)+body for k, body in rows)
        decoded = [(k,previous.unraw(body,self.widths[k])) for k,body in rows]
        words = sorted({q for _,line in decoded for q in line})
        rank = {q:i for i,q in enumerate(words)}
        width = (len(words)-1).bit_length()
        encoded = bytearray(b"\x01" + integer(len(words)) + previous.raw(words))
        for k, line in decoded:
            packed = sum(rank[q] << (i*width) for i,q in enumerate(line))
            encoded.extend(integer(k))
            encoded.extend(packed.to_bytes((len(line)*width+7)//8,"little"))
        return raw if len(raw) <= len(encoded) else bytes(encoded)

    def unpack(self):
        if not self.image:
            return []
        rows = []
        tag = self.image[0]
        offset = 1
        if tag == 1:
            count, offset = take(self.image,offset)
            end = offset+(52*count+7)//8
            words = previous.unraw(self.image[offset:end],count)
            width = (count-1).bit_length()
            mask = (1<<width)-1
            offset = end
        else:
            assert tag == 0
        while offset < len(self.image):
            key, offset = take(self.image,offset)
            d = self.widths[key]
            if tag == 1:
                end = offset+(d*width+7)//8
                packed = int.from_bytes(self.image[offset:end],"little")
                assert packed >> (d*width) == 0
                body = previous.raw(tuple(words[(packed >> (j*width)) & mask] for j in range(d)))
            else:
                end = offset+(d*52+7)//8
                body = self.image[offset:end]
            rows.append((key,body))
            offset = end
        assert offset == len(self.image)
        return rows

    def admit(self, key, words):
        body = previous.raw(words)
        if len(self.pack([(key,body)])) > self.cap:
            return
        rows = [(k,v) for k,v in self.unpack() if k != key]
        rows.append((key,body))
        candidate = self.pack(rows)
        while len(candidate)>self.cap:
            rows.pop(0)
            self.metrics["evictions"] += 1
            candidate = self.pack(rows)
        if candidate != self.image:
            self.metrics["image_bytes_written"] += len(candidate)
        self.image = candidate
        self.metrics["peak_client"] = max(self.metrics["peak_client"],len(self.image))
        assert self.unpack() == rows

    def read(self, q, archive):
        if self.image:
            self.metrics["dict_query_states" if self.image[0] else "raw_query_states"] += 1
        if len(self.unpack()) == len(self.widths):
            self.metrics["all_resident_reads"] += 1
        return super().read(q,archive)


def test_codec():
    c = InternPool(128)
    c.widths=[1]*3+[5]*20
    # A single repeated word costs no reference bits in the dictionary.
    for d, arr in ((1,[(k,(0,)) for k in range(3)]),
                   (5,[(k,(2**52-1,4,0,9,7)) for k in range(3,23)]),
                   (5,[(3,tuple(range(5))) ])):
        raw=[(k,previous.raw(w)) for k,w in arr]
        c.image=c.pack(raw)
        assert c.unpack()==raw
        if len(arr)>1:
            assert c.image[0]==1
    assert c.pack([])==b""


def evaluate(records):
    memo = Maintained()
    intern = InternPool(128)
    writers = [Client("PlusByte"),Client("Fused")]
    servers = [Server("PlusByte"),Server("Fused")]
    history = []
    peaks = 0
    try:
        for i,(words,reads) in enumerate(records):
            row = tuple(words)
            for w,s in zip(writers,servers):
                s.write(i,row,w.write(row,replies=True))
            memo.write(row)
            intern.write(row)
            history.append(row)
            def memo_bytes():
                size = sum(map(len,memo.client.codes))+len(memo.meta)
                assert size <= intern.cap
                return size
            peaks = max(peaks,memo_bytes())
            for step,q in reads:
                expected=[(k,old) for k,old in enumerate(history) if q in old]
                assert memo.read(q,servers[0])==expected,(step,"QueryMaintain")
                assert intern.read(q,servers[1])==expected,(step,"InternPool")
                peaks = max(peaks,memo_bytes())
        memo.metrics["peak_client"]=peaks
        for client,server in zip((memo,intern),servers):
            m=client.metrics
            assert server.finish().get("selects",0)==m["sql"]
            m["exchange"]=16*m["sql"]+8*m["rows"]+m["blob"]
        return {"QueryMaintain":dict(memo.metrics),"InternPool":dict(intern.metrics)}
    finally:
        for s in servers:
            s.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    test_codec()
    previous_rows=transfer_io.read(HERE.parent/"placement/task_metrics.json.gz")
    streams=[(p,i,r) for p,i,_,_,r in inputs()]
    streams += [("Spring"+p,i,r) for p,i,_,_,_,r in transfer_io.sessions()]
    new={}
    for panel,sid,records in streams:
        key=panel+"/"+sid
        data=evaluate(records)
        r=previous_rows[key]
        for k,v in data.items():
            assert v.get("reads",0)==r["queries"]
            assert v.get("peak_client",0)<=r["base_final"]+128
        new[key]=data
        r["arms"].update(data)
    scores={}
    for panel in sorted({r["panel"] for r in previous_rows.values()}):
        group=[r for _,r in sorted(previous_rows.items()) if r["panel"]==panel]
        groups=[("all",group)]
        if panel.startswith("Spring"):
            groups += [("new",[r for r in group if r["new_project"]]),("seen",[r for r in group if not r["new_project"]])]
        for label,records in groups:
            totals={}
            contrasts={}
            for arm in ("QueryMaintain","InternPool"):
                stats=sum((Counter(r["arms"][arm]) for r in records),Counter())
                stats["peak_client"]=max((r["arms"][arm].get("peak_client",0) for r in records),default=0)
                totals[arm]=dict(stats)
                contrasts[arm]=interval(records,"PlusBoth",arm)
            scores[panel+"/"+label]=dict(totals=totals,contrasts=contrasts)
    for name,value in (("task_metrics.json.gz",new),("results.json",scores)):
        path=HERE/name
        if args.verify:
            assert transfer_io.read(path)==value
        else:
            body=compact(value)+b"\n"
            with path.open("xb") as file:
                file.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)
    print("Verified",len(new),"sessions;",scores["Spring0/new"]["contrasts"])


if __name__=="__main__":
    main()
