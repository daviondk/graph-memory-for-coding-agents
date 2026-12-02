"""Evaluate all external search windows under matched independent and grouped withdrawals."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
from core import HERE,SOURCES,branchable,bounds,enumerate_groups,extrema,ranks,read,save,windows


def evaluate(win):
    es,blocks=win["events"],win["blocks"];fixed=blocks[-1]
    result,work=extrema(es,blocks,1<<(len(blocks)-1))
    oracle,slots=enumerate_groups(es,blocks,True)
    independent=bounds(es,fixed)
    branch,r=branchable(es,blocks)
    assert r==work["max_partial_free"]
    free_groups=sum(x.bit_count()>=2 for x in blocks[:-1])
    c=Counter(windows=1,events=len(es),groups=len(blocks),free_multi=free_groups,free_partial=len(branch),
              informative_windows=int(free_groups>0),mixed_windows=int(r>0),files=len(result),
              group_worlds=1<<(len(blocks)-1),independent_worlds=1<<(len(es)-fixed.bit_count()),
              unique_rankings=work["unique_orders"],calls=work["candidate_mask_calls"])
    assert set(result)==set(oracle)==set(independent)
    saved={};orders={}
    def position(mask,file):
        if mask not in orders:
            orders[mask]={p:j for j,p in enumerate(ranks(es,mask),1)}
        return orders[mask][file]
    for p,(lo,hi,absent,m1,m2) in result.items():
        ind=independent[p]
        assert oracle[p][:3]==(lo,hi,absent)
        assert not any(m&fixed!=fixed or any((m&g) not in (0,g) for g in blocks) for m in (m1,m2))
        assert not any(ind[k]&fixed!=fixed for k in ("best_mask","worst_mask"))
        assert position(m1,p)==lo and position(m2,p)==hi
        assert position(ind["best_mask"],p)==ind["low"] and position(ind["worst_mask"],p)==ind["high"]
        assert ind["low"]<=lo<=hi<=ind["high"] and ind["can_be_absent"]==absent
        pos=lo<=3; sure=hi<=3 and not absent
        ip=ind["low"]<=3; ig=ind["high"]<=3 and not absent
        c["group_possible"]+=pos;c["group_guaranteed"]+=sure
        c["ind_possible"]+=ip;c["ind_guaranteed"]+=ig
        c["lost"]+=int(ip and not pos);c["gained"]+=int(sure and not ig)
        c["best_changes"]+=int(ind["low"]!=lo);c["worst_changes"]+=int(ind["high"]!=hi)
        c["absence_possible"]+=absent;c["rank_holes"]+=int(slots[p].bit_count()!=hi-lo+1)
        saved[p]=[lo,hi,int(absent),m1,m2,hex(slots[p]),ind["low"],ind["high"],ind["best_mask"],ind["worst_mask"]]
    return saved,c,r


def run(which):
    registry=read(SOURCES[which]/"episodes.json.gz")
    original=[v["task"] for v in registry.values()]
    reads=[a for v in registry.values() for a in v["reads"]]
    panel=Counter(); units=defaultdict(set); projects=defaultdict(set)
    rhist=Counter(); events=[]; example={}; ids=defaultdict(set)
    for w in windows(which):
        files,c,r=evaluate(w)
        panel.update(c);rhist[r]+=1
        for key,present in (("has_search",True),("informative",c["informative_windows"]),("partial",c["mixed_windows"]),
             ("lost",c["lost"]),("gained",c["gained"]),("membership_changed",c["lost"]+c["gained"]),
             ("best_changed",c["best_changes"]),("worst_changed",c["worst_changes"]),("endpoints_changed",c["best_changes"]+c["worst_changes"])):
            if present:
                panel["windows_"+key]+=1
                units[key].add(w["task"]);projects[key].add(w["project"])
        for p,(lo,hi,a,m1,m2,rankbits,il,ih,im1,im2) in files.items():
            for kind,yes in (("lost",il<=3<lo),("gained",hi<=3<ih and not a)):
                if yes:
                    ids[kind].add((w["task"],p))
                    key=(len(w["events"]),w["session"],w["stop"],p)
                    if kind not in example or key<example[kind][0]:
                        example[kind]=(key,dict(session=w["session"],task=w["task"],project=w["project"],file=p,
                          stop=w["stop"],times=w["times"],blocks=w["blocks"],file_state=files[p]))
        events.append(dict(session=w["session"],task=w["task"],project=w["project"],stop=w["stop"],blocks=w["blocks"],
                           stamps=w["times"],max_partial=r,counts=c,files=files))
    for k in ("lost","gained","membership_changed","partial","endpoints_changed","informative"):
        units[k];projects[k]
    return dict(counts=dict(panel),tasks={k:len(v) for k,v in units.items()},projects={k:len(v) for k,v in projects.items()},
                max_partial_per_window=dict(rhist),distinct_changed_task_file={k:len(v) for k,v in ids.items()},
                examples={k:v[1] for k,v in example.items()},included_sessions=len(registry),included_tasks=len(set(original)),
                successful_reads=sum(v[2] and v[1] is not None for v in reads),
                successful_unknown_reads=sum(v[2] and v[1] is not None and v[3] is None for v in reads),
                input_sha=sha256((SOURCES[which]/"episodes.json.gz").read_bytes()).hexdigest()),events


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");opt=cli.parse_args()
    res={}
    for run_id in SOURCES:
        result,details=run(run_id);res[run_id]=result
        save("windows-"+run_id+".json.gz",details,opt.verify)
        print(run_id,result["counts"],flush=True)
    save("results.json",res,opt.verify)
