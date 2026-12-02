"""Freeze all page-access plans, bytes and answers with strictly prefix-built indexes."""
import argparse
from pages import Input, encode, query, decode_page
from predict import save, totals, transitions


def forecasts():
    output = {}
    for uid,run,task,saved,omitted,headers,next_event in transitions():
        historical = totals(omitted)
        header,pages = encode(historical)
        assert {k:v for page in pages if page for k,v in decode_page(page).items()} == historical
        live = totals([*saved,next_event])
        arms={}
        for plan in ("Threat","StaticMax","Sequential","All"):
            candidates,order,bytes_read = query(live,Input(header,pages),plan)
            arms[plan]=dict(top=candidates,pages=order,bytes=bytes_read)
        output[uid]=dict(task=task,run=run,header=len(header),full=sum(map(len,pages)),arms=arms)
    return output


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    save("blocks/predictions.json.gz",forecasts(),args.verify)
