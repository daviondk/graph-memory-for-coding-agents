"""Serialize actual ordered search windows and complete sessions; count every payload byte."""
from collections import Counter,defaultdict
from hashlib import sha256
import gzip
import json
import sys

from binary import HERE,KINDS,encode
from evaluate import windows
from io72 import R71


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def save(name,obj,verify):
    path=HERE/name
    data=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert data==(gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes())
    else:
        path.write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)


def inputs():
    rows=defaultdict(list)
    for w in windows():
        rows[(w["run"],w["session"])].append((w["stop"],w["events"]))
    for (run,sid),points in sorted(rows.items()):
        points.sort()
        history=[v[-1] for _,v in points]
        for i,(stop,events) in enumerate(points):
            assert stop==i+1 and events==history[max(0,stop-16):stop]
        yield run,sid,history,points


def build(verify):
    # Offsets and frame lengths in the distribution manifest support random inspection;
    # each measured record itself is self-delimiting, independent of this metadata.
    frames=bytearray()
    manifest=[]
    counts=defaultdict(Counter)
    def write(run,scope,sid,stop,es):
        sizes={}
        details={}
        for scheme in KINDS:
            data,stats=encode(es,scheme)
            begin=len(frames)
            frames.extend(data)
            sizes[scheme]=len(data)
            details[scheme]=[begin,len(data)]
            for label in (run,"all"):
                c=counts[(label,scope)]
                for key,value in stats.items():
                    c[scheme+"_"+key]+=value
                c[scheme+"_bytes"]+=len(data)
        for label in (run,"all"):
            c=counts[(label,scope)]
            c["records"]+=1
            c["event_references"]+=len(es)
            for key,base in (("filtered","raw"),("cohort","raw"),("cohort","filtered")):
                status="less" if sizes[key]<sizes[base] else ("equal" if sizes[key]==sizes[base] else "more")
                c[key+"_vs_"+base+"_"+status]+=1
        manifest.append(dict(run=run,scope=scope,session=sid,stop=stop,frames=details))
    for run,sid,history,points in inputs():
        write(run,"session",sid,len(history),history)
        for stop,window in points:
            write(run,"window",sid,stop,window)
    out={}
    for (run,scope),v in sorted(counts.items()):
        out[run+"/"+scope]=dict(v,raw_plus_filtered=v["raw_bytes"]+v["filtered_bytes"],
                                 raw_plus_cohort=v["raw_bytes"]+v["cohort_bytes"])
    coverage={}
    for run,filename in (("2","external_content/events.json.gz"),("3","next_read_external/episodes.json.gz"),("4","next_read_replication/episodes.json.gz")):
        bank=load(R71/filename)
        coverage[run]=dict(roster=len(bank),active=out[run+"/session"]["records"],
                           empty=len(bank)-out[run+"/session"]["records"],input_sha256=sha256((R71/filename).read_bytes()).hexdigest())
    path=HERE/"records.bin.gz"
    if verify:
        assert gzip.decompress(path.read_bytes())==frames
    else:
        path.write_bytes(gzip.compress(frames,mtime=0))
    save("manifest.json.gz",manifest,verify)
    save("results.json",dict(coverage=coverage,panels=out,plain_container=len(frames),
         container_sha256=sha256(frames).hexdigest(),distribution_bytes=path.stat().st_size),verify)
    for k,v in out.items():
        print(k,v["records"],[v[t+"_bytes"] for t in KINDS])


if __name__=="__main__":
    build("--verify" in sys.argv)
