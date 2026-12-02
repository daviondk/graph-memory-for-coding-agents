"""Two local SQLite and trace exhibits. Use the standard library to serve on loopback."""
import argparse
import gzip
import html
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND/"retention/bound"))
from cache_boundary import ANCHORS, Archive, decide, old_search, ordered_top, positive

CSS="""*{box-sizing:border-box}body{margin:0;color:#142c34;background:#f4f3ed;font:17px/1.5 'Segoe UI',sans-serif}main{max-width:980px;margin:0 auto;padding:24px}nav{display:flex;gap:26px;border-bottom:1px solid #aeb9b6;padding:8px 0 15px}a{color:#095d57;text-underline-offset:4px}h1{font:600 clamp(30px,5vw,47px)/1.02 Georgia,serif;letter-spacing:-.03em;margin:28px 0 14px}h2{font:600 24px/1.15 Georgia,serif}p{max-width:77ch}.controls{display:flex;align-items:end;gap:22px;flex-wrap:wrap;margin:22px 0}label{display:grid;gap:4px;font-size:15px}select,button{padding:7px 12px;font:inherit;border:1px solid #73918b;background:white;color:#173c37;border-radius:4px}button{background:#145d54;color:white;cursor:pointer}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(285px,100%),1fr));gap:16px;margin:18px 0}article{padding:0 20px 14px;background:white;border:1px solid #c5d0ca;border-top:4px solid #187569}article+article{border-top-color:#bd7027}.bits{font:600 22px/1.4 Consolas,monospace;letter-spacing:2px}.path{font:600 24px/1.4 Georgia,serif}.sub{color:#42595c;font-size:15px}.tablewrap{overflow-x:auto}table{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%;background:white}th,td{text-align:right;padding:8px;border-bottom:1px solid #ccd3d0}th:first-child,td:first-child{text-align:left}th{font-size:14px;color:#42595c}details{margin-top:12px}summary{cursor:pointer}footer{margin-top:24px;border-top:1px solid #bcc8c2;padding-top:12px;font-size:14px}"""

def page(title,body):
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' "
            "content='width=device-width, initial-scale=1'><title>"+html.escape(title)+"</title><style>"
            +CSS+"</style><main><nav><a href='?'>Archive decision</a><a href='?view=trace'>Recorded session</a>"
            "</nav><h1>"+html.escape(title)+"</h1>"+body+"</main></html>")


def selector(name,title,value,options):
    rows="".join(f"<option value='{k}' {'selected' if k==value else ''}>{html.escape(str(label))}</option>"
                 for k,label in options)
    return f"<label>{title}<select name='{name}'>{rows}</select></label>"


def file_name(path):
    if path in ANCHORS:
        return "ABC"[path]
    return ("q" if (path-3)%2 else "r")+str((path-3)//2+1)


def labels(paths):
    return ", ".join(file_name(p) for p in paths)


def memory_view(b,i):
    m=8
    word=0b10001101
    controls=("<form class='controls'>"+selector("b","Retained metadata",b,[(k,f"{k} bits") for k in range(9)])
              +selector("i","Next file probe",i,[(j,"q"+str(j+1)) for j in range(8)])
              +"<button>Run both decisions</button></form>")
    body=("<p>Two histories returned A, B, C after each of the first two searches. Their released "
          "searches differed in one file. Send the same next search to both and inspect the SQLite access.</p>"+controls
          +f"<p>New search <b>A, B, q{i+1}</b>. The cache records the first {b} of eight file pairs.</p><div class='cards'>")
    for title,bit in (("History with the queried file",True),("History without the queried file",False)):
        physical=(word | (1<<i)) if bit else (word & ~(1<<i))
        paths=old_search(physical,m)
        cached=physical & ((1<<b)-1)
        archive=Archive()
        try:
            archive.ingest(paths)
            answer,restore=decide(cached,b,i,archive)
            probes=archive.probes
            if answer!=ordered_top([paths,ANCHORS,(0,1,positive(i))]):
                raise ValueError("two ranking implementations disagree")
        finally:
            archive.db.close()
        chars="".join(str((cached>>j)&1) if j<b else "·" for j in range(8))
        decision="Restore old source" if restore else "Keep old source released"
        body+=(f"<article><h2>{title}</h2><div class='sub'>Visible cache</div><div class='bits'>{chars}</div>"
               f"<p class='sub'>Updated order<br><b class='path'>{labels(answer)}</b></p>"
               f"<p><b>{probes} archive SELECT</b><br>{decision}</p>"
               f"<details><summary>Inspect original evidence</summary><p>{labels(paths)}</p></details></article>")
    p=(8-b)/8
    return page("What survives a memory release?",body+"</div>"
                +f"<p>With independent, uniformly likely probes this budget forces an archive lookup on "
                f"<b>{100*p:g}%</b> of queries in this family. The reader shown here attains that minimum.</p>"
                "<footer>Constructed histories · exact fractional votes · traced in-memory SQLite queries</footer>")


def load_traces():
    data=json.loads(gzip.decompress((ROUND/"retention/decisions.json.gz").read_bytes()))
    def gap(row):
        return sum((s["Myopic"][1]+4*s["Myopic"][2])-(s["Offline"][1]+4*s["Offline"][2])
                   for s in row["policies"]["4"])
    return {p:max(((uid,r) for uid,r in data.items() if uid.startswith(p+"/")),key=lambda v:(gap(v[1]),v[0]))
            for p in ("3","4")}


def trace_view(panel,traces):
    uid,example=traces[panel]
    steps=example["policies"]["4"]
    controls=("<form class='controls'><input type='hidden' name='view' value='trace'>"
              +selector("panel","Execution",panel,[(p,"Claude Code run "+p) for p in ("3","4")])
              +"<button>Show session</button></form>")
    body=("<p>Follow protected groups after each completed search. Both plans guarantee the same three files "
          "under all permitted source withdrawals. Advance knowledge can make keeping an extra group worthwhile.</p>"
          +controls+"<div class='tablewrap'><table><thead><tr><th>Search</th><th>Online groups</th>"
          "<th>Rent + 4 × admitted</th><th>Hindsight groups</th><th>Rent + 4 × admitted</th></tr></thead><tbody>")
    totals=[0,0]
    for i,record in enumerate(steps,1):
        body+=f"<tr><td>{i}</td>"
        for j,policy in enumerate(("Myopic","Offline")):
            mask,rent,admitted=record[policy]
            groups=", ".join(str(g) for g in range(mask.bit_length()) if mask>>g & 1)
            totals[j]+=rent+4*admitted
            body+=f"<td>{groups}</td><td>{rent} + 4 × {admitted}</td>"
        body+="</tr>"
    body+=(f"</tbody></table></div><p>Session cost <b>{totals[0]} online</b> and "
           f"<b>{totals[1]} with hindsight</b>.</p><footer>Recorded SWE-rebench agent searches · "
           f"largest absolute hindsight saving in this panel · session {html.escape(uid)}. "
           "Costs are placement units. Access to planning metadata is outside this calculation.</footer>")
    return page("When to keep a search group",body)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path,_,query=self.path.partition("?")
        if path!="/":
            self.send_error(404)
            return
        args={k:v[-1] for k,v in parse_qs(query).items()}
        try:
            if args.get("view","memory")=="trace":
                result=trace_view(args.get("panel","3"),self.server.traces)
            elif args.get("view","memory")=="memory":
                b,i=int(args.get("b",2)),int(args.get("i",3))
                if b not in range(9) or i not in range(8):
                    raise ValueError("argument out of range")
                result=memory_view(b,i)
            else:
                raise ValueError("unknown example")
        except (ValueError,KeyError):
            self.send_error(400)
            return
        data=result.encode()
        self.send_response(200)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def server(port):
    http=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    http.traces=load_traces()
    return http


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",type=int,default=8782)
    args=cli.parse_args()
    with server(args.port) as http:
        print(f"http://127.0.0.1:{http.server_port}",flush=True)
        http.serve_forever()
