"""Generate vector diagrams for the paper from the saved rankings and the executable SQLite scenario."""
import importlib.util
import gzip
import json
from pathlib import Path
import reportlab
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
for name, font in (("Graph", "Vera.ttf"), ("GraphB", "VeraBd.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(Path(reportlab.__file__).parent / "fonts" / font)))
from reportlab.lib.colors import HexColor

HERE=Path(__file__).resolve().parent
R63=HERE.parents[1]/"graph_memory_round63"
INK="#18313A"; TEAL="#116C6D"; MUTED="#465960"; LIGHT="#CFDCDB"; ORANGE="#995026"
Q="405caf34d52dc85b3655ad2f"
SHA="d8c56b0253640b9f180ee09093c38892d31661d7"


def module(name,file):
    spec=importlib.util.spec_from_file_location(name,file)
    v=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    return v


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


class Diagram:
    def __init__(self,name,w,h):
        self.c=Canvas(str(HERE/name),pagesize=(w,h),invariant=True,initialFontName="Graph")
        self.h=h
    def text(self,x,y,s,size=8,bold=False,color=INK,align="left"):
        c=self.c;c.setFillColor(HexColor(color));c.setFont("GraphB" if bold else "Graph",size)
        getattr(c,{"left":"drawString","right":"drawRightString","center":"drawCentredString"}[align])(x,self.h-y,s)
    def line(self,x,y,u,v,col=LIGHT,width=.7):
        c=self.c;c.setStrokeColor(HexColor(col));c.setLineWidth(width);c.line(x,self.h-y,u,self.h-v)
    def rect(self,x,y,w,h):
        c=self.c;c.setStrokeColor(HexColor(LIGHT));c.setFillColor(HexColor("#F6FAFA"))
        c.roundRect(x,self.h-y-h,w,h,4,fill=True,stroke=True)
    def arrow(self,x,y,u):
        self.line(x,y,u,y,MUTED,1);self.line(u-3,y-2,u,y,MUTED);self.line(u-3,y+2,u,y,MUTED)
    def finish(self):
        self.c.showPage();self.c.save()


def architecture():
    v=Diagram("architecture.pdf",252,134)
    v.text(3,10,"OFFLINE PREPARATION",8,True,TEAL)
    v.rect(3,16,104,28);v.text(9,28,"Prior Git events",9,True);v.text(9,39,"SHA, first parent, paths",7.5)
    v.rect(140,16,109,28);v.text(146,28,"Native top twenty",9,True);v.text(146,39,"query, base, original rank",7.5)
    v.line(56,44,56,51);v.line(195,44,195,51);v.line(56,51,195,51);v.line(126,51,126,56)
    v.rect(3,57,246,27);v.text(9,68,"Local SQLite evidence store",9,True)
    v.text(9,79,"task, anchor, candidate, slot, member  |  gold tables",7.5)
    v.text(3,98,"AT THE BROWSER",8,True,TEAL)
    v.rect(3,104,111,27);v.text(8,116,"Change evidence",9,True);v.text(8,126,"withdraw or restore a SHA",7.5)
    v.arrow(115,118,128)
    v.rect(130,104,119,27);v.text(136,116,"Replay file ranking",9,True);v.text(136,126,"inspect ranks and reveal gold",7.5)
    v.finish()


def outcome():
    v=Diagram("interventions.pdf",515,116)
    actor=module("actor",R63/"path_control/rank.py")
    row=read(R63/"codenib/inputs.json.gz")[Q]; index=next(i for i,f in enumerate(row["paths"]) if f.endswith("dashboardApp.ts"))
    old=actor.build_row(Q,row)[0]
    reduced=dict(row,events=[[e for e in s if e[0]!=SHA] for s in row["events"]])
    stripped=actor.build_row(Q,reduced)[0]
    values=[old[s].index(index)+1 for s in ("native","path","history","path_history")]+[stripped["path_history"].index(index)+1]
    assert values==[16,9,3,1,9]
    v.text(2,11,"A   Withdraw one observed commit",11,True)
    v.text(2,24,"CodeNib on Playwright  /  dashboardApp.ts",8.5,color=MUTED)
    labels=("Native","Path","History","Both","Withdraw SHA")
    xs=[15,64,114,168,224]
    for i,(x,n,s) in enumerate(zip(xs,values,labels)):
        v.text(x,49,str(n),17,True,ORANGE if i==4 else TEAL,"center")
        v.text(x,63,s,7.2,align="center")
    v.line(2,72,251,72);v.text(2,86,"Position 1 is best. Withdrawing d8c56b0 moves the file",8.6)
    v.text(2,99,"from the first position to the ninth at the same base.",8.6)
    v.line(258,2,258,109)
    v.text(269,11,"B   Advance an anchor's clock",11,True)
    v.text(269,24,"SQLite on w3lib  /  tests/test_encoding.py",8.5,color=MUTED)
    v.text(269,44,"Observed prefix",8,True);v.text(380,44,"Event join",8.2,True,align="center");v.text(473,44,"Edge masks",8.2,True,align="center")
    for y,lab,left,right in ((61,"Raw source BLOBs","53 B","24 B"),(77,"Same packed answer","24 B","24 B")):
        v.text(269,y,lab,8.2);v.text(380,y,left,9,True,TEAL,"center");v.text(473,y,right,9,True,TEAL,"center")
    v.line(269,84,510,84);v.text(269,99,"After eight simulated singleton edits, every co-change",8.5)
    v.text(269,111,"vote expires. The ranking falls back to the shared prior.",8.5)
    v.finish()


if __name__=="__main__":
    architecture();outcome()
