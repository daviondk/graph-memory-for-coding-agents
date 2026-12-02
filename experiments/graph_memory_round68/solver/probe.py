"""Run a selected benign implementation on ONE already-public input with time and memory limits."""
import inspect
import itertools
import json
from pathlib import Path
import sys
import types

def main():
    folder=Path(__file__).resolve().parent
    request=json.loads(sys.stdin.read())
    sys.path.insert(0,str(folder))
    try:
        # The operator supplied the selected algorithm, never the evaluator's target.
        name=request["selected"]
        mod=__import__("python_programs."+name,fromlist=[name])
        out=getattr(mod,name)(*request["args"])
        if isinstance(out,types.GeneratorType):out=list(itertools.islice(out,513))
        if isinstance(out,(list,tuple,str,dict)) and len(out)>512:
            print(json.dumps({"kind":"truncated","value":"more than 512 elements"})); return
        text=json.dumps(out,ensure_ascii=True,separators=(",",":"),sort_keys=True,allow_nan=False)
        if len(text)>3000:
            print(json.dumps({"kind":"truncated","value":"more than 3000 serialized characters"}));return
        print(json.dumps(dict(kind="value",value=json.loads(text)),ensure_ascii=True))
    except BaseException as ex:
        # Never leak stack frames, source paths, target names or arbitrary exception messages.
        print(json.dumps(dict(kind="exception",value=type(ex).__name__)))

if __name__=="__main__":
    main()
