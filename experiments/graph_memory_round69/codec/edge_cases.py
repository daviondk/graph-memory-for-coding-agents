"""Check the sparse row format across varint boundaries and long exception payloads."""
import argparse
from itertools import product
from bench import HERE,TAG,encode_list,offsets,pack,save,uint


def check():
    values=[0,1,63,64,127,128,255,256,16383,16384,2**32-1,2**40,2**63-1]
    rows=marked=long_prefix=0
    for den,count in product(values,(0,1,2,63,64,126,127,128,255)):
        raw=encode_list([den,*values])
        extra=encode_list(v for i in range(count) for v in (values[i%len(values)],i))
        tagged=pack(uint(len(extra))+extra+raw)
        start,stop=offsets(tagged)
        assert tagged[stop:]==raw and tagged[start:stop]==extra
        assert tagged.startswith(TAG)==bool(count)
        assert count or tagged==raw
        rows+=1
        marked+=bool(count)
        long_prefix+=len(extra)>=128
    return dict(rows=rows,marked=marked,multibyte_lengths=long_prefix,largest_integer=max(values))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=check()
    save(HERE/"edge-cases.json",facts,args.verify)
    print(facts)
