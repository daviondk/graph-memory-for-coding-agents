"""A necessary set of source groups for reaching an exact rank through withdrawals."""
from urllib.parse import parse_qs


def parameters(query):
    fields={"sid","stop","mode","file","mask","k"}
    parts=parse_qs(query,keep_blank_values=True)
    if set(parts)!=fields or any(len(values)!=1 for values in parts.values()):
        raise ValueError("Supply sid, stop, mode, file, mask and k exactly once.")
    values={key:part[0] for key,part in parts.items()}
    if values["mode"] not in ("independent","grouped"):
        raise ValueError("Unknown group mode.")
    for key in ("sid","stop","file","mask","k"):
        value=values[key]
        if not value.isascii() or not value.isdecimal() or len(value)>19:
            raise ValueError("Expected a nonnegative archive integer for "+key)
        values[key]=int(value)
        if values[key]>=2**63 or (key in ("sid","stop","k") and values[key]==0):
            raise ValueError("Integer outside the archive range for "+key)
    return values


def guidance(window,order,file_id,mask,k):
    name=str(file_id)
    current=next((r for r in order if r["file"]==name),None)
    result=dict(sid=window["sid"],stop=window["stop"],mode=window["mode"],mask=mask,k=k,
                file=name,known=name in window["names"],rank=current["rank"] if current else None,
                score=current["score"] if current else None,ranking=order,groups=[],basis=None)
    if current is None:
        return dict(result,status="unreachable",reason="file_absent")
    if current["rank"]==k:
        return dict(result,status="attained",reason="already_at_rank")
    if len(order)<k:
        return dict(result,status="unreachable",reason="too_few_live_files")
    below=current["rank"]>k
    result["basis"]="current_leaders" if below else "target"
    protected={row["file"] for row in order[:k]} if below else {name}
    for group in window["masks"][1:]:
        if group&mask!=group:
            continue
        events=[e for i,e in enumerate(window["events"]) if group&(1<<i)]
        intersects=protected.intersection(path for e in events for path in e["files"])
        if intersects:
            result["groups"].append(dict(mask=group,events=[e["seq"] for e in events],
                                         touches=sorted(intersects,key=window["names"].__getitem__)))
    if not result["groups"]:
        return dict(result,status="unreachable",reason="no_withdrawable_support")
    return dict(result,status="necessary_set",reason="touch_a_leader" if below else "touch_target")
