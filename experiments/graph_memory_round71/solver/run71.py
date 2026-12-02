"""Generate two real repairs before requesting any public expected result."""
import tempfile
from pathlib import Path
from common71 import HERE, PRIOR, digest, read, save, verify
import run69 as shared

rt=shared.runtime
rt.SEED=710317
ALT=("\nA previous proposal was:\n{first}\nPropose the most plausible different one-line correction. "
     "You may retain the first one if there is no plausible alternative.")


def generate():
    verify("input-seal.json")
    assert not (HERE/"calls.json.gz").exists()
    partial="calls.partial.json.gz"
    calls=read(partial) if (HERE/partial).exists() else {}
    reference=read("hardware.json",PRIOR)
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".llama-") as tmp:
        rt.local.HERE=Path(tmp)
        with rt.local.local() as hw:
            assert all(hw[k]==reference[k] for k in ("model_sha256","server_sha256"))
            save("hardware.json",hw)
            for i,c in enumerate(read("panel.json.gz"),1):
                q=c["id"]
                if q in calls: continue
                text=shared.user_text(c,[])
                pair={}
                for name in ("A","B"):
                    user=text if name=="A" else text+ALT.format(first=pair["A"]["text"])
                    head,tail=rt.render(shared.SYSTEM,user)
                    tokens=head+tail
                    rec=rt.call(tokens,rt.LINE,96)
                    pair[name]=dict(**rec,prompt_sha=digest(user),cap_reached=rec["n_output"]==96)
                calls[q]=pair
                save("next.partial.json.gz",calls)
                (HERE/"next.partial.json.gz").replace(HERE/partial)
                print(i,q,pair["A"]["n_output"],pair["B"]["n_output"],flush=True)
    save("calls.json.gz",calls)
    (HERE/partial).unlink(missing_ok=True)


if __name__=="__main__":
    generate()
