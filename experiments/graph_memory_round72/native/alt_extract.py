"""Decode CodeStory's native tree diagram and first-child instrument receipts, without publishing trace text."""
import hashlib
import json
import re
from collections import Counter,defaultdict
from pathlib import PurePosixPath
from urllib.parse import quote
from cohort import HERE,S3,read,save,sha,get
from extract import NUMBERED,path

TREE=re.compile(r"^((?: {4}|│   )*)(?:└──|├──) \[[^]]+\] Node \(([^)]*)\)")
ANSI=re.compile(r"\x1b\[[0-9;]*m")
QUOTED=r'"(?:\\.|[^"\\])*"'
ROOTDIR=re.compile(r"^/tmp/tmp[a-zA-Z0-9_-]+/?$")
NAMES={"ListFiles":"list_files","SearchFileContentWithRegex":"search_files","TerminalCommand":"execute_command",
       "OpenFile":"read_file","AttemptCompletion":"attempt_completion","SemanticSearch":"semantic_search",
       "CodeEditing":"code_edit_input","RepoMapGeneration":"get_repo_map","RunTests":"run_tests","LSPDiagnostics":"lsp_diagnostics"}
BEGIN="START OF TRAJECTORY"
GREP_HEAD="Here's the result of running the search query"


def quoted(s,k):
    found=re.search(r"(?:\{|,)\s*"+k+r":\s*("+QUOTED+")",s)
    if found:
        try:
            return json.loads(found[1])
        except ValueError:
            return None
    return None


def normalize(s,root):
    if not isinstance(s,str):
        return None
    if root and s.startswith(root+"/"):
        s=s[len(root)+1:]
    return path(s)


def blocks(txt):
    active=None
    for line in txt.splitlines():
        if re.fullmatch(r"=+\s*START OF TRAJECTORY\s*=+",line):
            active=[]
        elif active is not None and re.fullmatch(r"=+\s*END OF TRAJECTORY\s*=+",line):
            yield active
            active=None
        elif active is not None:
            active.append(ANSI.sub("",line))


def shape(lines):
    try:
        index=lines.index("MCTS Tree")+1
    except ValueError:
        return [],[]
    nodes=[]
    stack=[]
    for line in lines[index:]:
        found=TREE.match(line)
        if not found:
            break
        level=len(found[1])//4
        if level>len(stack) or (not level and nodes):
            return [],[]
        stack=stack[:level]
        i=len(nodes)
        nodes.append(dict(id=i,parent=stack[-1] if stack else None,name=found[2].split(", ")[0]))
        stack.append(i)
    child=defaultdict(list)
    for n in nodes:
        child[n["parent"]].append(n["id"])
    chain=[]
    i=child[None][0] if child[None] else None
    while i is not None:
        chain.append(i)
        i=child[i][0] if child[i] else None
    return nodes,chain


def detailed(lines):
    out=[]
    for i,line in enumerate(lines):
        if line!="## Action Taken:":
            continue
        if i+4>=len(lines) or lines[i+3]!="## Observation:":
            return []
        try:
            a,o=json.loads(lines[i+1]),json.loads(lines[i+4])
        except ValueError:
            return []
        name="Error" if a.startswith("Errored(") else ""
        tid=quoted(a,"tool_use_id")
        what=re.search(r"tool_input_partial: (\w+)\(",a)
        if what:
            tool=what[1]
            if tool=="CodeEditorParameters":
                cmd=re.search(r"command: (\w+)",a)
                kind={"View":"view","Create":"create","StrReplace":"str_replace","Insert":"insert","UndoEdit":"undo_edit"}
                name="str_replace_editor::"+kind.get(cmd[1] if cmd else "", "unknown")
            else:
                name=NAMES.get(tool,"unknown:"+tool)
        result=quoted(o,"message") or ""
        ok=o.startswith("ActionObservation {") and re.search(r'expect_correction: false,\s*metadata:',o) is not None
        out.append(dict(tid=sha(tid.encode())[:24] if tid else None,name=name,action=a,receipt=o,message=result,ok=ok))
    return out


def observations(code,context):
    act,name,msg=code["action"],code["name"],code["message"]
    directory=(quoted(act,"directory_path") or "").rstrip("/")
    if name in ("list_files","search_files") and ROOTDIR.fullmatch(directory):
        context=directory
    if not code["ok"]:
        return context,[],None
    files=[]
    if name=="search_files" and msg.startswith(GREP_HEAD+"\n"):
        pths=re.findall(r"(?m)^([^\n│]+)\n│----$",msg)
        files=list(dict.fromkeys(f for p in pths if (f:=normalize(p,context))))
    arg=quoted(act,"path") or quoted(act,"fs_file_path")
    file=normalize(arg,context)
    target=None
    if file:
        if name=="read_file":
            tag=re.match(r"Here's the full content of the file:\s*<fs_file_path>\s*([^<>]+?)\s*</fs_file_path>",msg)
            if tag and normalize(tag[1],context)==file:
                target=("read",file)
        if name.startswith("str_replace_editor::"):
            rendered=json.dumps(arg,ensure_ascii=False)
            has_file=rendered in msg.splitlines()[0] or arg in msg[:max(180,len(arg)+100)]
            numbered=bool(NUMBERED.search(msg))
            if name.endswith("::view") and has_file and numbered and "cat -n" in msg[:160]:
                target=("read",file)
            if name.endswith(("::str_replace","::insert")) and (("FileContentUpdated("+rendered+")") in code["receipt"] or (has_file and numbered and re.search(r"has been edited",msg[:400],re.I))):
                target=("edit",file)
    return context,files,target


def log_projection(blob):
    sections=[]
    stats=Counter()
    for block in blocks(blob.decode("utf-8","replace")):
        tree,first=shape(block)
        info=detailed(block)
        matched=bool(first) and len(info)==len(first) and all(tree[i]["name"]==d["name"] for i,d in zip(first,info))
        stats["printed_sections"]+=1
        stats["shape_failed"]+=not bool(tree)
        stats["detail_alignment_failed"]+=not matched
        node_data={}
        if matched:
            root=None
            for i,rec in zip(first,info):
                root,fs,y=observations(rec,root)
                node_data[i]=dict(fs=fs,y=y,tid=rec["tid"],fingerprint=sha((rec["action"]+"\u001e"+rec["receipt"]).encode())[:24])
                if rec["name"]=="search_files":
                    stats["search_attempts"]+=1
                    stats["search_with_supported_files"]+=bool(fs)
                if rec["name"] in ("read_file","str_replace_editor::view","str_replace_editor::insert","str_replace_editor::str_replace"):
                    stats["open_edit_attempts"]+=1
                    stats["confirmed_open_edit"]+=bool(y)
        for n in tree:
            n.update(node_data.get(n["id"],dict(fs=[],y=None,tid=None,fingerprint=None)))
            n["fully_observed"]=matched and n["id"] in first
        sections.append(dict(nodes=tree,first=first,align=matched,detail_count=len(info),
                    type_mismatch=[] if matched else [[tree[i]["name"],v["name"]] for i,v in zip(first,info) if tree[i]["name"]!=v["name"]]))
    return sections,dict(stats)


def sweexp(blob):
    vals=json.loads(blob)
    if not isinstance(vals,list):
        return [],dict(unrecognized=1)
    ns=[n for n in vals if isinstance(n,dict) and isinstance(n.get("node_id"),int)]
    with_parent=[n for n in ns if "parent_id" in n or "previous_state_id" in n]
    child_count=sum("children" in n for n in ns)
    stats=dict(released_node_id_entries=len(ns),explicit_parent_entries=len(with_parent),native_children_fields=child_count,
               unique_node_ids=len({n["node_id"] for n in ns}))
    if with_parent or child_count:
        raise ValueError("unexpected_native_parent_fields_require_inspection")
    return [],stats


def main():
    all_rows=[]
    labels={}
    statuses=[]
    for r in read(HERE/"alt-cohort.json")["roster"]:
        try:
            blob,head=get(S3+quote(r["key"]),r["bytes"],{"If-Match":'"'+r["etag"]+'"'})
            assert len(blob)==r["bytes"] and hashlib.md5(blob).hexdigest()==r["etag"]
            sect,stat=(log_projection(blob) if r["key"].endswith(".log") else sweexp(blob))
            allfiles={f for s in sect for n in s["nodes"] for f in n["fs"]}
            allfiles.update(n["y"][1] for s in sect for n in s["nodes"] if n["y"])
            ids={f:i for i,f in enumerate(sorted(allfiles,key=lambda p:sha(("R71-tree|"+p).encode())),1)}
            all_rows.append(dict(id=r["id"],release=r["release"],sections=sect,stats=stat,sha256=sha(blob)))
            ys=[]
            for j,s in enumerate(sect):
                for n in s["nodes"]:
                    n["fs"]=[ids[f] for f in n["fs"]]
                    gold=n.pop("y")
                    if gold: ys.append([j,n["id"],gold[0],ids[gold[1]]])
            labels[r["id"]]=ys
            statuses.append([r["id"],"ok"])
        except (OSError,ValueError,TypeError) as err:
            statuses.append([r["id"],str(err)[:160]])
    save(HERE/"alt-projection.json.gz",all_rows)
    save(HERE/"alt-closed-labels.json.gz",labels)
    save(HERE/"alt-extraction-status.json",statuses)
    print("extracted",len(all_rows))


if __name__=="__main__":
    main()
