"""Independent per-index replay. This diagnostic is evaluated only after test scoring."""
import argparse
import ast
from fractions import Fraction
from common71 import digest, read, safe69, save, verify
from grade69 import patch


def normalized(out,truth):
    if out["kind"]!="value": return out["kind"],out["value"]
    try: v=ast.literal_eval(out["value"])
    except (ValueError,SyntaxError): return "repr",out["value"]
    return "value",bool(v) if truth else v


def audit():
    verify("decision-seal.json")
    panels=read("panel.json.gz"); expected=read("expectations.json.gz")
    decisions=read("decisions.json.gz"); calls=read("calls.json.gz")
    labels={r["id"]:r["success"] for r in read("case-results.json.gz")}
    cases={}; total=Fraction(0)
    for c in panels:
        q=c["id"]; d=decisions[q]; fit=labels[q]
        programs={k:patch(c,v["text"])[0] for k,v in calls[q].items()}
        valid=[k for k,s in programs.items() if s]
        base=valid[0] if valid else "A"
        matches={}; dif=[]; possible=[]
        if len(valid)==2:
            for i,probe in enumerate(c["probes"]):
                outcomes=[]
                for k in ("A","B"):
                    r=safe69.sandbox(dict(source=programs[k],entry=c["entry"],cases=[dict(**probe,expect=expected[q][i])]))
                    obs=r.get("observations",[])
                    if r["status"]!="ok" or len(obs)!=1 or obs[0]["kind"] not in ("value","exception"):
                        break
                    outcomes.append(obs[0])
                if len(outcomes)!=2: continue
                possible.append(i)
                if normalized(outcomes[0],probe["truth"])!=normalized(outcomes[1],probe["truth"]):
                    dif.append(i)
                matches[i]="B" if not outcomes[0]["match"] and outcomes[1]["match"] else "A"
        assert possible==d["available"] and dif==d["differences"]
        if possible:
            most=(dif or possible)[0]; rand=min(possible,key=lambda i:digest(f"R71/hash/{q}/{i}"))
            for k,chosen in (("disagreement",most),("chronological",possible[0]),("hash",rand)):
                assert d["indices"][k]==chosen and d["choices"][k]==matches[chosen]
            success=Fraction(sum(int(fit[matches[i]]) for i in possible),len(possible))
        else:
            assert all(d["choices"][k]==base for k in ("disagreement","chronological","hash"))
            success=Fraction(int(fit[base]))
        total+=success
        cases[q]=dict(expected_uniform_success=str(success),choice_per_index=matches)
    return dict(n=len(cases),expected_number_correct=str(total),expected_accuracy=str(total/len(cases)),
                fraction=float(total/len(cases)),cases=cases)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=audit()
    if args.verify:
        import json
        assert json.loads(json.dumps(result))==read("uniform-audit.json")
    else: save("uniform-audit.json",result)
    print(result["expected_number_correct"],result["expected_accuracy"])
