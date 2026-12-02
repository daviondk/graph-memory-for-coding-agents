"""Reproduce the local route masks from the sealed anonymous projection, without SQLite."""
import argparse
import sys

from transfer_io import HERE, EXP, R84, hashfile, read, require, save

sys.path.insert(0,str(R84/"general"))
import routes

EXTERNAL = [
    R84/"general/routes.py", R84/"general/wide.py", R84/"general/grade_general.py",
    R84/"general/server.py", R84/"history/plans.py", R84/"history/freeze.py",
    R84/"codec/tagcodec.py", R84/"actions/roster.json.gz", R84/"codec/snapshot.py",
    EXP/"graph_memory_round83/codec/sqlcodec.py",
    EXP/"graph_memory_round83/behavior/prepare_behavior.py",
    EXP/"graph_memory_round82/replication/prepare.py", EXP/"graph_memory_round71/external/extract.py",
]


def forecasts(bank):
    output = {}
    for sid,rows in sorted(bank.items()):
        clients = [routes.Client(m) for m in routes.MODES]
        masks = []
        for words,queries in rows:
            for c in clients:
                c.write(tuple(words))
            calls = []
            for step,q in queries:
                mask = sum((1<<i) for i,c in enumerate(clients) if c.route(q)[0])
                calls.append([step,mask])
            masks.append([len(words),calls])
        output[sid] = masks
    return output


def freeze(verify):
    cat = read(HERE/"catalog.json.gz")
    ledger = read(HERE/"ledger.json.gz")
    bank = read(HERE/"inputs.json.gz")
    require(set(ledger)==set(cat["selected"]) and
            set(bank)=={k for k,v in ledger.items() if v["status"]=="included"}, "input keys")
    old = {(r["project"],r["task"]) for r in read(R84/"actions/roster.json.gz").values()}
    from hashlib import sha256
    require({(sha256(("swe-rebench-r71/project/"+repo).encode()).hexdigest()[:20],task)
             for repo,task in cat["july_pairs"]}==old, "public/legacy July repository crosswalk")
    old_names = {repo.lower().rstrip("/") for repo,t in cat["july_pairs"]}
    require(all(v["prior_project"]==(v["repo"].lower().rstrip("/") in old_names)
                for v in cat["selected"].values()), "new/seen classification")
    save("forecasts.json.gz",forecasts(bank),verify)
    names = ["PROTOCOL_RU.md","archive85.py","transfer_io.py","prepare_transfer.py","freeze_transfer.py",
             "catalog.json.gz","ledger.json.gz","inputs.json.gz","forecasts.json.gz"]
    save("seal.json",dict(files={n:hashfile(HERE/n) for n in names},
         dependencies={p.relative_to(EXP).as_posix():hashfile(p) for p in EXTERNAL},
         modes=list(routes.MODES)),verify)
    print("Frozen session route manifests:",len(bank))


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)
