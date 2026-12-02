"""Recheck each real answer and recorded reads via a narrow cursor and a file-by-file rational oracle."""
from collections import Counter
import sys
from reader import CONTRACTS,STRATEGIES,query
from synthetic import slow
from workload import HERE,read,sha,store,every

class AuditCursor:
    __slots__=("h","payload","headers_data","position_tape","lookup_tape","memo","rows_read","files_read","headers","header_bytes")
    def __init__(self,rows):
        # The reader uses only the protocol properties and methods; the two backing stores are separate.
        self.payload=dict(enumerate(reversed(rows)))
        self.headers_data={a:(len(r),(len(r).bit_length()+6)//7) for a,r in self.payload.items()}
        self.h=len(self.payload);self.position_tape=[];self.lookup_tape=[];self.memo={}
        self.rows_read=self.files_read=self.headers=self.header_bytes=0
    def next_row(self):
        a=self.rows_read
        row=self.payload[a];self.position_tape.append(a);self.rows_read+=1;self.files_read+=len(row)
        return row
    def width(self,a):
        assert self.rows_read<=a<self.h
        if a not in self.memo:
            self.memo[a],n=self.headers_data[a]
            self.lookup_tape.append(a);self.headers+=1;self.header_bytes+=n
        return self.memo[a]

def main(verify):
    receipts=read(HERE/"receipts.json.gz");stats=read(HERE/"results.json")
    audit={}
    for panel,entries in every():
        outcomes=Counter();physical=Counter()
        for ((key,(events,kind,target,official)),row) in zip(entries,receipts[panel],strict=True):
            q,j,i=key;assert (q,j,i,kind)==(row["id"],row["section"],row["node"],row["kind"])
            history=tuple(x for _,x in events)
            rank=slow(history)[:3]
            if official is not None:assert rank==official
            known=rank.index(target)+1 if target in rank else 0
            assert known==row["r"]
            outcomes.update(hit1=int(known==1),hit3=int(known>0),rr3_sixths=6//known if known else 0)
            for c in CONTRACTS:
                ordered=rank[:1] if c=="ordered1" else sorted(rank) if c=="set3" else rank
                assert ordered==row["answer"][c]
                for plan in STRATEGIES:
                    store_reader=AuditCursor(history)
                    value,rec=query(store_reader,c,plan)
                    assert value==ordered and list(rec)==row["work"][c][plan]
                    assert store_reader.position_tape==list(range(rec[0]))
                    assert len(set(store_reader.lookup_tape))==rec[2]
                    assert sum(len(history[~n]) for n in store_reader.position_tape)==rec[1]
                    physical["query_checks"]+=1
        by=stats["panels"][panel]["totals"]
        assert outcomes["hit1"]==by["ordered1"]["full"]["quality"]["hit1"]
        assert outcomes["hit3"]==by["set3"]["full"]["quality"]["hit3"]
        assert outcomes["rr3_sixths"]==by["ordered3"]["full"]["quality"]["rr3_sixths"]
        audit[panel]=dict(n=len(entries),exact_read_receipts=physical["query_checks"],quality=outcomes)
    audit["inputs"]={f:sha(HERE/f) for f in ("PROTOCOL_RU.md","synthetic.json","results.json","receipts.json.gz")}
    store(HERE/"audit.json",audit,verify);print(audit)

if __name__=="__main__":main("--verify" in sys.argv)
