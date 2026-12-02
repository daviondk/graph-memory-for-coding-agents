"""A necessary set of source groups for reaching an exact rank through withdrawals."""
from urllib.parse import parse_qs
from itertools import combinations


def parameters(query):
    fields={"sid","stop","mode","file","mask","k"}
    parts=parse_qs(query,keep_blank_values=True)
    if set(parts)-{"strategy"}!=fields or any(len(values)!=1 for values in parts.values()):
        raise ValueError("Supply sid, stop, mode, file, mask and k exactly once.")
    values={key:part[0] for key,part in parts.items()}
    if values["mode"] not in ("independent","grouped"):
        raise ValueError("Unknown group mode.")
    strategy=values.setdefault("strategy","leaders")
    if strategy not in ("leaders","minimum_pair"):
        raise ValueError("Unknown guidance strategy.")
    for key in ("sid","stop","file","mask","k"):
        value=values[key]
        if not value.isascii() or not value.isdecimal() or len(value)>19:
            raise ValueError("Expected a nonnegative archive integer for "+key)
        values[key]=int(value)
        if values[key]>=2**63 or (key in ("sid","stop","k") and values[key]==0):
            raise ValueError("Integer outside the archive range for "+key)
    if strategy=="minimum_pair" and values["k"]!=2:
        raise ValueError("The minimum-pair strategy requires k=2.")
    return values


def guidance(window,order,file_id,mask,k,strategy="leaders"):
    name=str(file_id)
    current=next((r for r in order if r["file"]==name),None)
    result=dict(sid=window["sid"],stop=window["stop"],mode=window["mode"],mask=mask,k=k,
                file=name,known=name in window["names"],rank=current["rank"] if current else None,
                score=current["score"] if current else None,ranking=order,groups=[],basis=None,
                strategy=strategy,compared_files=[])
    if current is None:
        return dict(result,status="unreachable",reason="file_absent")
    if current["rank"]==k:
        return dict(result,status="attained",reason="already_at_rank")
    if len(order)<k:
        return dict(result,status="unreachable",reason="too_few_live_files")
    below=current["rank"]>k
    result["basis"]="current_leaders" if below else "target"
    compared=order[:k] if below else [current]
    groups=[]
    for group in window["masks"][1:]:
        if group&mask!=group:
            continue
        events=[e for i,e in enumerate(window["events"]) if group&(1<<i)]
        groups.append((group,events,{path for e in events for path in e["files"]}))
    if below and strategy=="minimum_pair":
        result["basis"]="minimum_pair"
        # A multi-event group contributes one possible action, regardless of its event count.
        eligible=order[:current["rank"]-1]
        supports={row["file"]:0 for row in eligible}
        for i,(_,_,paths) in enumerate(groups):
            for path in paths.intersection(supports):
                supports[path] |= 1<<i
        compared=min(combinations(eligible,2),key=lambda pair:
                     (supports[pair[0]["file"]]|supports[pair[1]["file"]]).bit_count())
    result["compared_files"]=list(compared)
    protected={r["file"] for r in compared}
    for group,events,files in groups:
        intersects=protected.intersection(files)
        if intersects:
            result["groups"].append(dict(mask=group,events=[e["seq"] for e in events],
                                         touches=sorted(intersects,key=window["names"].__getitem__)))
    if not result["groups"]:
        return dict(result,status="unreachable",reason="no_withdrawable_support")
    reason="touch_compared_rival" if result["basis"]=="minimum_pair" else "touch_a_leader" if below else "touch_target"
    return dict(result,status="necessary_set",reason=reason)
