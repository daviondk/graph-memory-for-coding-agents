"""Recompute target-pair witnesses and verify the actual accepted test metadata from local files."""
from collections import Counter, defaultdict
from hashlib import sha1,sha256
from itertools import combinations
import gzip
import json
from pathlib import Path
import re
import sys
from inventory import BASE,HERE,addr,checksum_key
from small_screen import CD,kind,timestamp

TOKEN=re.compile(r"[a-f0-9]{20}\Z")
DIFF=re.compile(r"^diff --git a/([A-Za-z0-9@_.+/\-]+) b/([A-Za-z0-9@_.+/\-]+)$")
FILE_PART=re.compile(r"[A-Za-z0-9_@+\-][A-Za-z0-9_@.+\-]*\.[A-Za-z0-9_+\-]{1,14}\Z")


def read(name):
    raw=(HERE.parent/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def independent_submission(msgs, repo):
    out=set()
    for msg in msgs:
        meta=msg.get("extra") or {}
        if msg.get("role")!="exit" or meta.get("exit_status")!="Submitted":continue
        for line in (meta.get("submission") or "").splitlines():
            match=DIFF.fullmatch(line)
            if not match:continue
            path=match[2]
            parts=[p for p in path.split("/") if p and p!="."]
            if path.startswith("/") or ".." in parts or not parts or not FILE_PART.fullmatch(parts[-1]):continue
            out.add(sha256((repo+"\0"+"/".join(parts)).encode()).hexdigest()[:20])
    return out


def audit_rows():
    doc=read("manifest.json.gz");rows=read("all-projections.json.gz");report=read("results.json")
    inv=json.loads((HERE/"inventory.json").read_bytes())
    indexed={r[0].split("/")[-2]:r for r in doc["items"]}
    global_targets={t for _,t in doc["targets"]};full={k for k,v in rows.items() if not v.get("error")}
    assert checksum_key(full)==inv["full_ids_sha256"] and not full&global_targets
    target_sets={}
    nearest_candidates=set()
    for repo,target in doc["targets"]:
        slug,num=addr(target)
        allowed={k for k in indexed if k not in global_targets and addr(k)[0]==slug and addr(k)[1]<num}
        two=sorted(allowed,key=lambda k:addr(k)[1],reverse=True)[:2]
        target_sets[target]=(allowed,two)
        nearest_candidates.update(two)
    budget=0;small=set()
    for k in sorted(nearest_candidates,key=lambda k:sha256(("vibe74/"+indexed[k][0]).encode()).hexdigest()):
        size=indexed[k][1]
        if size<=512*1024 and budget+size<=24*1024**2:small.add(k);budget+=size
    assert checksum_key(small)==inv["small_ids_sha256"]
    accepted=Counter(); flags=Counter();go=Counter(); submitted=Counter(); nonmonotone=Counter()
    for k in sorted(full):
        row=rows[k]
        path,size,oid,lfs=indexed[k]
        data=(BASE/path).read_bytes()
        assert len(data)==size and sha256(data).hexdigest()==row["sha"]
        assert row["sha"]==lfs if lfs else sha1(b"blob "+str(size).encode()+b"\0"+data).hexdigest()==oid
        history=json.loads(data)
        msgs=history["messages"] if isinstance(history,dict) else history
        repo=k.rsplit("-",1)[0]
        subs=independent_submission(msgs,repo)
        assert set(row["submitted"])==subs, k
        submitted["sources"]+=1
        submitted["tokens"]+=len(subs)
        tests=[]; changes=defaultdict(list);searches=defaultdict(list)
        for i,event_type,paths in row["events"]:
            m=msgs[i];obs=msgs[i+1]; ext=obs["extra"]
            assert m["role"]=="assistant" and len(m["tool_calls"])==1 and obs["role"]=="tool"
            call=m["tool_calls"][0]
            assert m["tool_calls"][0]["id"]==obs["tool_call_id"] and call["function"]["name"]=="bash"
            assert type(ext["returncode"]) is int and ext["returncode"]==0 and not ext.get("exception") and not ext.get("exception_info")
            before,after=timestamp(m),timestamp(obs)
            if before is not None and after is not None:
                nonmonotone["timestamped"]+=1;nonmonotone["end_precedes_call"]+=after<before
            if event_type=="t":
                tests.append(i)
                raw=ext.get("raw_output") or ""
                cmd=json.loads(call["function"]["arguments"])["command"].strip()
                pref=CD.match(cmd)
                label=kind(pref[2] if pref else cmd) or "other"
                accepted[label]+=1
                flags["positive_failed_count"]+=bool(re.search(r"\b(?:[1-9]\d* (?:failed|errors?)|(?:failures|errors):\s*[1-9]\d*)\b",raw,re.I))
                flags["unittest_all_skipped"]+=bool(re.search(r"Ran ([1-9][0-9]*) tests?[^\n]*[\r\n\s]*OK\s*\(skipped=\1\)",raw))
                if label=="go":
                    go["results"]+=1
                    go["with_no_test_package"]+="[no test files]" in raw
                    go["with_ok_package"]+=bool(re.search(r"^ok\s+\S+\s+(?:[\d.]+s|\(cached\))",raw,re.M))
                    go["with_explicit_individual_pass"]+=bool(re.search(r"^--- PASS: ",raw,re.M))
            else:
                assert event_type in ("s","w")
                for p in paths:
                    assert TOKEN.fullmatch(p) and p in subs
                    (searches if event_type=="s" else changes)[p].append(i)
        targets={p for p in changes if any(s<w<t for s in searches[p] for w in changes[p] for t in tests)}
        assert set(row["chain"])==targets
    panels={}
    for section,own in [("primary",small),("secondary",full)]:
        total={}; traces=rows
        for label in ("chain","submitted"):
            baseline=read(section+"-"+label+".json.gz")
            unique_pairs=set();tokens=set();repo_set=set();any_n=0;two_n=0;shared_n=0
            for target,(allowed,nearest) in target_sets.items():
                usable=own&(set(nearest) if section=="primary" else allowed)
                sig={k:set(traces[k][label]) for k in usable if traces[k][label]}
                common=set()
                for a,b in combinations(sorted(sig),2):
                    both=sig[a]&sig[b]
                    if both:
                        unique_pairs.add((a,b));common.update(both)
                n=len(sig); any_n+=n>=1;two_n+=n>=2;shared_n+=bool(common)
                receipt=baseline[target]
                assert receipt[:3]==[len(usable),n,len(common)]
                if common:
                    p,a,b=receipt[3];assert a!=b and p in sig[a]&sig[b]
                    tokens.update(common);repo_set.add(addr(target)[0])
                else: assert receipt[3] is None
            expected=dict(sessions_with_any=sum(bool(rows[k][label]) for k in own),tasks_with_any=any_n,
                          tasks_with_two_sessions_having_any=two_n,targets_with_shared_file=shared_n,
                          repos_with_shared_file=len(repo_set),distinct_shared_file_tokens=len(tokens),unique_session_pairs=len(unique_pairs))
            assert expected==report[section]["signals"][label]
            total[label]=expected
        panels[section]=total
    return dict(parser_sha256=sha256((HERE.parent/"project.py").read_bytes()).hexdigest(),
      checked_sha=len(full),bytes=sum(indexed[k][1] for k in full),targets=len(target_sets),
      submission_direct=dict(submitted),panels=panels,accepted_tests=dict(accepted),diagnostic_flags=dict(flags),
      go=dict(go),event_times=dict(nonmonotone),independent_per_target_checks=len(target_sets)*4)


if __name__=="__main__":
    r=audit_rows();p=HERE/"replay.json";data=(json.dumps(r,sort_keys=True,indent=2)+"\n").encode()
    if "--verify" in sys.argv:assert p.read_bytes()==data
    else:p.write_bytes(data)
    print(r)

