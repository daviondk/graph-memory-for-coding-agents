"""Choose one more memory item using the frozen issue or a query produced from the accepted draft."""
import ast
import json
from pathlib import Path
import sys
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import cards
import generate as previous

rt=previous.rt
ARMS=("ISSUE","STATE")
rt.SEED=790712
QUERY="Given the issue, first code fragment, and your current draft, write a single concise search query for retrieving one more useful Python definition from memory. Use plain English or code identifiers. Output only the search query."
QUERY_RULE=r'root ::= [^\r\n]+'
REVIEW=(previous.SYSTEM + " An existing draft relative to the original source is shown first. "
    "Review it with the available source fragments and the original issue. Output KEEP to retain the current draft or a complete JSON replacement array "
    "relative to the ORIGINAL numbered source. [] restores the original file. Choose KEEP if the current draft is preferable.")
GRAMMAR=previous.GRAMMAR.replace('root ::= "[]"','root ::= "KEEP" | "[]"')
h=cards.h
def write(name,obj):
    (HERE/name).write_bytes((json.dumps(obj,ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode())
def read(name):return json.loads((HERE/name).read_bytes())
def definitions(iid,row):
    index,corpus={},{}
    for path,sha in row["modules"].items():
        raw=(cards.TASKS[iid]["src"]/path).read_bytes()
        assert h(raw)==sha
        src=raw.decode("utf8")
        lines=src.splitlines()
        by={}
        def visit(nodes,scope=()):
            for node in nodes:
                if isinstance(node,ast.ClassDef):
                    visit(node.body,scope+(node.name,))
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    name=".".join(scope+(node.name,))
                    by.setdefault(name,[]).append(node)
        visit(ast.parse(src).body)
        for name,nodes in by.items():
            if len(nodes)!=1:continue
            n=nodes[0]
            key=path+"::"+name
            index[key]=dict(path=path,name=name,start=n.lineno,end=n.end_lineno)
            corpus[key]=(name+" ")*3+path+" "+"\n".join(lines[n.lineno-1:n.end_lineno])
    assert len(index)==row["functions"]
    return index,corpus
def latest_diff(iid,ds):
    diff=ds[iid]["ONE"]["patch"]
    skeleton="\n".join(l for l in diff.splitlines() if l.startswith(("@@","+++","---","+","-")))
    return "Existing accepted draft (changes to the original code):\n"+(skeleton or "(unchanged)")
def retrieval(iid,row,q):
    index,corpus=definitions(iid,row)
    issue=cards.TASKS[iid]["issue"].read_text("utf8")
    a,b=cards.old.rank(corpus,issue)[:2]
    assert [a,b]==row["selection"]["LEX"]
    c=next((k for k in cards.old.rank(corpus,q) if k!=a),b) if q.strip() else b
    return dict(selected_cards={k:index[k] for k in {a,b,c}},selection={"ISSUE":[a,b],"STATE":[a,c]},modules=row["modules"])
def decode(iid,visible,response,old):
    if response=="KEEP":
        return old,"retain"
    diff,status=previous.make_patch(iid,visible,response)
    return (diff,status) if status in ("admitted","keep") else (old,"retain-"+status)
def run():
    assert not (HERE/"decision-seal.json").exists()
    source=cards.read("selection.json")["tasks"]
    ds=cards.read("decisions.json")
    old_seal=cards.read("decision-seal.json")
    assert all(h((HERE.parent/f).read_bytes())==v for f,v in old_seal.items())
    calls,decisions,queries={},{},{}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".work-") as tmp:
        rt.local.HERE=Path(tmp)
        with rt.local.local() as hw:
            write("hardware.json",hw)
            blank=rt.local.token(" ",False)
            assert len(blank)==1
            def invoke(lead,tail,budget,rule,limit):
                n=len(lead)+len(tail)
                assert n<=budget
                seq=lead+blank*(budget-n)+tail
                key=rt.prev.encode(seq)
                if key not in calls:
                    result=rt.call(seq,rule,limit)
                    assert result["token_sha"]==key and not result["transport_errors"]
                    calls[key]=result
                return key,calls[key]["text"]
            for iid,row in sorted(source.items()):
                old=ds[iid]["ONE"]["patch"]
                draft=latest_diff(iid,ds)
                query_body,visible=previous.prompt(iid,row,"ONE",ds[iid]["ONE"]["quota"])
                query_body+="\n\n"+draft
                lead,tail=rt.render(QUERY,query_body)
                key,q=invoke(lead,tail,2400,QUERY_RULE,32)
                queries[iid]=dict(call=key,query=q,user_sha=h(query_body),unpadded=len(lead)+len(tail))
                selected=retrieval(iid,row,q)
                decisions[iid]={}
                for quota in [64,48,36,26,18,12,8,4,2,1]:
                    entries={}
                    for arm in ARMS:
                        txt,shown=previous.prompt(iid,selected,arm,quota)
                        txt=draft+"\n\n"+txt
                        lead,tail=rt.render(REVIEW,txt)
                        entries[arm]=(txt,shown,lead,tail)
                    if all(len(x[2])+len(x[3])<=2400 for x in entries.values()):break
                for arm in sorted(ARMS,key=lambda a:h(iid+":"+a)):
                    txt,shown,lead,tail=entries[arm]
                    key,answer=invoke(lead,tail,2400,GRAMMAR,640)
                    diff,status=decode(iid,shown,answer,old)
                    decisions[iid][arm]=dict(call=key,unpadded=len(lead)+len(tail),quota=quota,visible=shown,user_sha=h(txt),
                         selected=selected["selection"][arm],patch=diff,status=status)
                    print(iid,arm,status,len(diff),flush=True)
    write("decisions.json",decisions)
    write("queries.json",queries)
    write("calls.json",calls)
    files=["PROTOCOL_RU.md","revise.py","hardware.json","queries.json","decisions.json","calls.json","../decision-seal.json"]
    write("decision-seal.json",{f:h((HERE/f).read_bytes()) for f in files})
if __name__=="__main__":
    run()
