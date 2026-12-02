"""Reset HybridLRU between every recorded action using only its bytes and public widths."""
import argparse
from collections import Counter
import json
import sys

from check import HERE,HYBRID,load,require
sys.path.insert(0,str(HYBRID))
from layout import Hybrid
from check_format import cold_decode,varint
from routes import Client
from server import Server


def client_from_bytes(data,widths):
    rows,parts=cold_decode(data,widths)
    copied=Hybrid("LRU")
    copied.widths=list(widths)
    copied.cap=128+sum(min(26,(width*52+7)//8) for width in widths)
    if not data or data[0]==2:
        image=b""
    elif data[0]==3:
        length,start=varint(data,1)
        image=data[start:start+length]
    else:
        image=data
    copied.image=image
    copied.sketches=[parts.get(i) for i in range(len(widths))]
    require(data==copied.serialize() and len(data)<=copied.cap,"fully paid canonical image")
    require([k for k,_ in copied.unpack()]==list(rows),"serialized LRU order")
    return copied


class Recorded(Server):
    def query(self,q):
        body=super().query(q)
        self.receipts.append(tuple(body))
        return body


def replay(records,task):
    warm=Hybrid("LRU")
    store=Recorded("PlusByte")
    writer=Client("PlusByte")
    gold=[]
    counts=Counter()
    try:
        for i,(words,reads) in enumerate(records):
            row=tuple(words)
            cold=client_from_bytes(warm.serialize(),[len(x) for x in gold])
            store.write(i,row,writer.write(row,replies=True))
            gold.append(row)
            warm.write(row)
            cold.write(row)
            require(warm.serialize()==cold.serialize(),"write diverged after cold restore")
            counts["writes"]+=1
            for step,q in reads:
                cold=client_from_bytes(warm.serialize(),[len(x) for x in gold])
                gold_result=[(j,record) for j,record in enumerate(gold) if q in record]
                store.receipts=[]
                warm_result=warm.read(q,store)
                expected=store.receipts
                store.receipts=[]
                cold_result=cold.read(q,store)
                require(expected==store.receipts and warm_result==cold_result==gold_result,
                        "restored plan, returned key/BLOB or ordered answer diverged")
                require(warm.serialize()==cold.serialize(),"read changed successor image")
                counts["reads"]+=1
                counts["sql"]+=len(expected)
        require(warm.metrics["sql"]==task["methods"]["HybridLRU"].get("sql",0),"frozen SQL count")
    finally:
        store.db.close()
    return counts


def main():
    meta=load(HYBRID/"catalog.json.gz")["selected"]
    bank=load(HYBRID/"inputs.json.gz")
    journal=load(HYBRID/"task_metrics.json.gz")
    out={}
    for run in (2,3):
        total=Counter()
        for sid,records in bank.items():
            if meta[sid]["run"]!=run or meta[sid]["prior_project"]:
                continue
            total.update(replay(records,journal[f"Spring{run}/{sid}"]))
            total["sessions"]+=1
        out[f"Spring{run}"]=dict(total)
    return out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    data=main()
    path=HERE/"cold.json"
    if args.collect:
        with path.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(data,f,indent=2,sort_keys=True)
            f.write("\n")
    else:
        require(json.loads(path.read_bytes())==data,"recorded cold-restore audit")
    print(data)
