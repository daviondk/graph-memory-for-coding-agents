"""Choose a probe using candidate behavior before revealing one expected outcome."""
import argparse
import ast
from common71 import digest, fingerprints, read, safe69, save, verify
from grade69 import patch

POLICIES=("disagreement","chronological","hash")


def observe(c,src,i,expected="None"):
    if not src: return None
    probe=dict(**c["probes"][i],expect=expected)
    result=safe69.sandbox(dict(source=src,entry=c["entry"],cases=[probe]))
    obs=result.get("observations",[])
    if result["status"]!="ok" or len(obs)!=1 or obs[0]["kind"] not in ("value","exception"):
        return dict(kind="unavailable",reason=result["status"] if not obs else obs[0]["kind"])
    x=obs[0]
    return dict(kind=x["kind"],value=x["value"],match=x["match"])


def output_class(observation,truth):
    kind=observation["kind"]
    raw=observation["value"]
    if kind!="value": return kind,raw
    try: val=ast.literal_eval(raw)
    except (SyntaxError,ValueError): return "repr",raw
    return "value",bool(val) if truth else val


def select(id,probes,predictions):
    available=[i for i in range(len(probes))
               if all(predictions[k][i]["kind"]!="unavailable" for k in ("A","B"))]
    differences=[i for i in available if output_class(predictions["A"][i],probes[i]["truth"])!=
                                         output_class(predictions["B"][i],probes[i]["truth"])]
    if not available: return available,differences,dict.fromkeys(POLICIES)
    return available,differences,dict(disagreement=(differences or available)[0],chronological=available[0],
                                      hash=min(available,key=lambda i:digest(f"R71/hash/{id}/{i}")))


def run():
    verify("input-seal.json")
    calls=read("calls.json.gz")
    env=read("expectations.json.gz")
    results={}
    for c in read("panel.json.gz"):
        q=c["id"]
        pair={k:patch(c,calls[q][k]["text"]) for k in ("A","B")}
        sources={k:s for k,(s,_) in pair.items()}
        valid=[k for k,s in sources.items() if s is not None]
        first=valid[0] if valid else "A"
        n=len(c["probes"]); pre={}; revealed={}
        available=[]; differences=[]; slots=dict.fromkeys(POLICIES)
        if len(valid)==2:
            for src in dict.fromkeys(sources.values()):
                all_probes=[]
                for i in range(n):
                    item=observe(c,src,i)
                    item.pop("match",None)
                    all_probes.append(item)
                pre[src]=all_probes
            available,differences,slots=select(q,c["probes"],{k:pre[s] for k,s in sources.items()})
        choices={"A":"A","B":"B","first_valid":first}
        for name,i in slots.items():
            selected=first
            if i is not None:
                if i not in revealed:
                    matches={}
                    for key in ("A","B"):
                        if key=="B" and sources["A"]==sources["B"]:
                            matches[key]=matches["A"]
                        else:
                            obs=observe(c,sources[key],i,env[q][i])
                            assert obs["kind"]==pre[sources[key]][i]["kind"] and obs["value"]==pre[sources[key]][i]["value"]
                            matches[key]=obs["match"]
                    revealed[i]=matches
                if list(revealed[i].values()).count(True)==1:
                    selected=next(k for k,passed in revealed[i].items() if passed)
            choices[name]=selected
        results[q]=dict(status={k:v[1] for k,v in pair.items()},candidate_sha={k:digest(s) if s else None for k,s in sources.items()},
            available=available,differences=differences,indices=slots,choices=choices,
            predicted={digest(src):p for src,p in pre.items()},revealed={str(k):v for k,v in revealed.items()},
            physical_measurements=len(pre)*n,physical_verifications=len(revealed)*len(set(sources.values())),
            logical_probes=n*2 if len(valid)==2 else 0)
    return results


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=run()
    if args.verify:
        verify("decision-seal.json")
        assert result==read("decisions.json.gz")
    else:
        save("decisions.json.gz",result)
        save("decision-seal.json",fingerprints(["input-seal.json","calls.json.gz","decisions.json.gz","hardware.json"]))
    print("Selected tasks",len(result))
