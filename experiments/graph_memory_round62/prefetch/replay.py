"""Equal-byte LRU service of reads against immutable base revision objects."""
from collections import Counter,OrderedDict,defaultdict
import random
from shared import HERE,read,dump
CAPS=(16384,65536,262144)
POLICIES=("demand","first","last","singleton","singleton_keep","singleton_noevict","oracle_singleton")


class Store:
    def __init__(self,cap):
        self.cap=cap
        self.entries=OrderedDict()
        self.staged=set()
        self.used=0
        self.stats=Counter()

    def remove(self,h,reason):
        n=self.entries.pop(h)
        self.used-=n
        self.stats[reason]+=1
        if h in self.staged:
            self.stats["unused_prefetch_bytes"]+=n
            self.stats["unused_prefetch_objects"]+=1
            self.staged.remove(h)

    def put(self,h,n,stage):
        assert n<=self.cap and h not in self.entries
        while self.used+n>self.cap:
            self.remove(next(iter(self.entries)),"evictions")
        self.used+=n
        self.entries[h]=n
        if stage:self.staged.add(h)
        self.stats["peak_bytes"]=max(self.stats["peak_bytes"],self.used)

    def expire(self,demand,keep):
        if not keep:
            for h in list(self.staged):
                if h!=demand:self.remove(h,"cancelled")

    def get_demand(self,obj):
        self.stats["demand_events"]+=1
        if not obj or obj["status"]!="present":
            self.stats["demand_unavailable"]+=1
            return
        h,n=obj["oid"],obj["size"]
        self.stats["demand_available"]+=1
        if h in self.entries:
            self.stats["demand_hits"]+=1
            self.entries.move_to_end(h)
            if h in self.staged:
                self.staged.remove(h)
                self.stats["used_prefetch_objects"]+=1
                self.stats["used_prefetch_bytes"]+=n
            return
        self.stats["demand_misses"]+=1
        self.stats["demand_bytes"]+=n
        if n>self.cap:self.stats["demand_oversize"]+=1
        else:self.put(h,n,False)

    def prefetch(self,obj,no_evict):
        self.stats["spec_offers"]+=1
        if obj["status"]!="present":
            self.stats["spec_unavailable"]+=1
            return
        h,n=obj["oid"],obj["size"]
        if h in self.entries:self.stats["deduplicated"]+=1
        elif n>self.cap:self.stats["spec_oversize"]+=1
        elif no_evict and self.used+n>self.cap:self.stats["no_space"]+=1
        else:
            self.put(h,n,True)
            self.stats["spec_reads"]+=1
            self.stats["spec_bytes"]+=n


def play(s,objects,cap,rule):
    state=Store(cap)
    current=None
    log=[]
    events=s["events"]
    def blob(i):
        return objects[s["address"][str(i)]]
    for i,e in enumerate(events):
        before=state.stats.copy()
        demand=e[0] in ("open","window")
        obj=blob(e[1]) if demand else None
        h=obj.get("oid") if obj else None
        state.expire(h,rule=="singleton_keep")
        choice=None
        if demand:
            state.get_demand(obj)
            current=e[1]
        elif e[0] in ("find_file","search_dir") and rule!="demand":
            ids=[p for p in e[1] if p!=current]
            if ids and (rule in ("first","last") or len(ids)==1):
                choice=ids[-1] if rule=="last" else ids[0]
                proposed=blob(choice)
                allowed=True
                if rule=="oracle_singleton":
                    nxt=events[i+1] if i+1<len(events) else ["end"]
                    allowed=nxt[0] in ("open","window") and proposed["status"]=="present" and blob(nxt[1]).get("oid")==proposed["oid"]
                if allowed:state.prefetch(proposed,rule=="singleton_noevict")
        assert 0<=state.used<=cap and sum(state.entries.values())==state.used
        delta={k:v-before[k] for k,v in state.stats.items() if v!=before[k]}
        if delta:
            log.append(dict(step=i,offered=choice,delta=delta,resident=state.used))
    before=state.stats.copy()
    state.expire(None,False)
    final={k:v-before[k] for k,v in state.stats.items() if v!=before[k]}
    if final:log.append(dict(step=len(events),offered=None,delta=final,resident=state.used))
    z=state.stats
    z["all_bytes"]=z["demand_bytes"]+z["spec_bytes"]
    z["all_reads"]=z["demand_misses"]+z["spec_reads"]
    assert z["spec_reads"]==z["used_prefetch_objects"]+z["unused_prefetch_objects"]
    assert z["spec_bytes"]==z["used_prefetch_bytes"]+z["unused_prefetch_bytes"]
    return dict(issue=s["issue"],actor=s["actor"],metrics=dict(z),events=log)


def combine(rows):
    total=Counter()
    for r in rows:total.update(r["metrics"])
    total["peak_bytes"]=max(r["metrics"].get("peak_bytes",0) for r in rows)
    return dict(total)


def difference(rows,baseline):
    groups=defaultdict(Counter)
    for ours,base in zip(rows,baseline,strict=True):
        assert (ours["issue"],ours["actor"])==(base["issue"],base["actor"])
        for k in ("demand_misses","all_bytes"):
            groups[ours["issue"]][k]+=ours["metrics"].get(k,0)-base["metrics"].get(k,0)
    vals=list(groups.values())
    rng=random.Random(62013)
    # Bootstrap the total across 54 task clusters of the same size as the original panel.
    bins={k:[] for k in ("demand_misses","all_bytes")}
    for _ in range(20000):
        items=rng.choices(vals,k=len(vals))
        for k in bins: bins[k].append(sum(p[k] for p in items))
    return {k:dict(delta=sum(s[k] for s in vals),task_boot95=[sorted(v)[499],sorted(v)[19499]],
                   lower_tasks=sum(p[k]<0 for p in vals),higher_tasks=sum(p[k]>0 for p in vals))
            for k,v in bins.items()}


def build():
    streams=read(HERE/"streams.json.gz")
    objects=read(HERE/"bindings.json.gz")
    allruns,totals={},{}
    for cap in CAPS:
        panel={m:[play(s,objects,cap,m) for s in streams] for m in POLICIES}
        totals[cap]={m:dict(metrics=combine(rs),actors={a:combine([r for r in rs if r["actor"]==a])
                       for a in sorted({s["actor"] for s in streams})}) for m,rs in panel.items()}
        totals[cap]["singleton"]["vs_demand"]=difference(panel["singleton"],panel["demand"])
        allruns[cap]=panel
    return {"results.json":totals,"read-log.json.gz":allruns}


if __name__=="__main__":
    for n,v in build().items():dump(n,v)
