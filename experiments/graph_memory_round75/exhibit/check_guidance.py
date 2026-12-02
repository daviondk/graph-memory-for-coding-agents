"""Verify HTTP guidance against relational archive rows and every possible further withdrawal."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from serve import HERE, ThreadingHTTPServer, archive, handler, open_read, get_window, ranking


CASES = [(3, 3, "independent", 8), (107, 4, "grouped", 4339409859939438)]


def fetch(host, query, expected=200):
    try:
        response = urlopen(host + "/api/guidance?" + query, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        assert response.status == expected, (query, response.status)
        obj = json.load(response)
    if expected != 200:
        assert obj["error"]
    return obj


def check_window(db, host, case):
    sid, stop, mode, example_file = case
    window = get_window(db, sid, stop, mode)
    groups = dict(db.execute("SELECT ordinal,mask FROM source_group WHERE session=? AND stop=? AND mode=?",
                             (sid, stop, mode)))
    masks = [groups[0]]
    for ordinal in range(1, len(groups)):
        masks += [mask | groups[ordinal] for mask in masks]
    orders = {mask: ranking(db, window, mask) for mask in masks}
    ranks = {mask: {r["file"]:r["rank"] for r in order} for mask, order in orders.items()}
    # Inspect the underlying source rows separately; the API uses the window serialization.
    incidences = list(db.execute("SELECT seq,raw FROM mention WHERE session=? AND seq BETWEEN ? AND ?",
                                 (sid, window["start"], stop)))
    members = {seq: {str(raw) for s, raw in incidences if s == seq}
               for seq in range(window["start"], stop+1)}
    universe = set().union(*members.values())
    unknown = str(1 + max(map(int, universe)))
    assert unknown not in universe
    statuses, reasons, abridged = Counter(), Counter(), []
    descendant_tests = successes = disjunction_checks = 0
    for mask, order in orders.items():
        for file in sorted(universe | {unknown}, key=int):
            entry = next((r for r in order if r["file"] == file), None)
            for k in (1, 2, 3, 5):
                q = dict(sid=sid, stop=stop, mode=mode, file=file, mask=mask, k=k)
                reply = fetch(host, urlencode(q))
                assert {key: reply[key] for key in q} == q
                assert reply["ranking"] == order and reply["known"] == (file in universe)
                assert (reply["rank"], reply["score"]) == ((entry["rank"], entry["score"]) if entry else (None,None))
                rank = ranks[mask].get(file)
                expected, basis = [], None
                if rank is None:
                    reason = "file_absent"
                elif rank == k:
                    reason = "already_at_rank"
                elif len(order) < k:
                    reason = "too_few_live_files"
                else:
                    below = rank > k
                    basis = "current_leaders" if below else "target"
                    watched = {q["file"] for q in order[:k]} if below else {file}
                    for index, group in sorted(groups.items()):
                        if index == 0 or group & ~mask:
                            continue
                        events = [s for s in members if group >> (s-window["start"]) & 1]
                        touched = watched & set().union(*(members[s] for s in events))
                        if touched:
                            expected.append(dict(mask=group, events=events,
                                                 touches=sorted(touched,key=window["names"].__getitem__)))
                    reason = ("touch_a_leader" if below else "touch_target") if expected else "no_withdrawable_support"
                status = "attained" if rank == k else "necessary_set" if expected else "unreachable"
                assert (reply["basis"],reply["groups"],reply["reason"],reply["status"]) == (basis,expected,reason,status)
                statuses[status] += 1
                reasons[reason] += 1
                for child in masks:
                    if child & ~mask:
                        continue
                    descendant_tests += 1
                    if ranks[child].get(file) == k:
                        successes += 1
                        assert status != "unreachable"
                        if rank != k:
                            disjunction_checks += 1
                            assert any(child & group["mask"] == 0 for group in expected)
                if int(file) == example_file and k == 2:
                    abridged.append(dict(mask=mask,rank=rank,status=status,
                                        next_group_masks=[x["mask"] for x in expected]))
    return dict(sid=sid, stop=stop, mode=mode, known_files=len(universe), masks=sorted(masks),
                statuses=dict(statuses), reasons=dict(reasons), descendant_pairs=descendant_tests,
                successful_pairs=successes, nontrivial_necessary_set_checks=disjunction_checks,
                example_raw=str(example_file), example_at_k2=sorted(abridged,key=lambda row:-row["mask"]))


def check():
    with archive(None) as path, closing(open_read(path)) as db:
        class Quiet(handler(path)):
            def log_message(self, *_): pass
        with ThreadingHTTPServer(("127.0.0.1",0), Quiet) as http:
            host = f"http://127.0.0.1:{http.server_port}"
            thread = Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                results = [check_window(db,host,case) for case in CASES]
                base = dict(sid=3,stop=3,mode="independent",file=8,mask=7,k=2)
                invalid = [
                    (urlencode(dict(base,mask=3)),400), (urlencode(dict(base,mask=8)),400),
                    (urlencode(dict(base,mask=-1)),400), (urlencode(dict(base,k=0)),400),
                    (urlencode(dict(base,k=2**63)),400), (urlencode(dict(base,mode="unknown")),400),
                    (urlencode(dict(base,sid=107,stop=4,mode="grouped",mask=9)),400),
                    (urlencode(dict(base,sid=999999)),404), (urlencode(dict(base,stop=99999)),404),
                    (urlencode(base)+"&mask=7",400), (urlencode(base)+"&foo=0",400),
                    (urlencode({k:v for k,v in base.items() if k!="file"}),400),
                ]
                for q, status in invalid:
                    fetch(host,q,status)
                sparse = fetch(host,urlencode(dict(base,k=20)))
                assert (sparse["rank"],sparse["status"],sparse["reason"],sparse["groups"]) == (
                    8,"unreachable","too_few_live_files",[])
                f8 = {r["mask"]:r for r in results[0]["example_at_k2"]}
                assert f8[7]["next_group_masks"] == [1] and f8[6]["rank"] == 6 and f8[4]["rank"] == 2
            finally:
                http.shutdown()
                thread.join()
    return dict(windows=results,invalid_requests=len(invalid),out_of_reach_k20_checked=True,
                page_sha256=sha256((HERE/"case.html").read_bytes()).hexdigest(),
                necessary_but_insufficient_f8=dict(start=7,withdraw_mask=1,remaining_mask=6,rank=6,target=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    receipt = HERE/"guidance-verification.json"
    result = check()
    data = (json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if args.verify:
        assert receipt.read_bytes() == data
    else:
        receipt.write_bytes(data)
    print([(w["mode"],sum(w["statuses"].values()),w["descendant_pairs"]) for w in result["windows"]])
