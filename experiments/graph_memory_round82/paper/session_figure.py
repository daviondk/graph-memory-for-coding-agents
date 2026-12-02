"""Plot measured cumulative placement in the selected recorded session."""
import sys
from pathlib import Path
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, String
from reportlab.graphics import renderPDF
from reportlab.lib import colors

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"exhibit"))
from serve import load_traces


def figure(dest):
    _, row=load_traces()["4"]
    steps=row["policies"]["4"]
    chart=LinePlot()
    chart.x,chart.y,chart.width,chart.height=38,25,199,92
    chart.data=[]
    for policy in ("Myopic","Offline"):
        total=0
        points=[(0,0)]
        for t,decision in enumerate(steps,1):
            _,rent,admission=decision[policy]
            total+=rent+4*admission
            points.append((t,total))
        chart.data.append(points)
    chart.xValueAxis.valueMin=0
    chart.xValueAxis.valueMax=len(steps)
    chart.xValueAxis.valueSteps=[0,2,4,6,8,11]
    chart.yValueAxis.valueMin=0
    chart.yValueAxis.valueMax=500
    chart.yValueAxis.valueSteps=[0,100,200,300,400,500]
    for axis in (chart.xValueAxis,chart.yValueAxis):
        axis.labels.fontSize=8
        axis.strokeColor=colors.HexColor("#475559")
    for idx,shade in enumerate(("#136a5b","#924f19")):
        chart.lines[idx].strokeColor=colors.HexColor(shade)
        chart.lines[idx].strokeWidth=1.6
    chart.lines[1].strokeDashArray=[4,2]
    d=Drawing(302,139)
    d.add(chart)
    d.add(String(4,128,"Cumulative placement cost",fontSize=9))
    d.add(String(126,4,"Search",fontSize=9))
    d.add(String(242,112,"489 online",fontSize=9,fillColor=colors.HexColor("#136a5b")))
    d.add(String(242,96,"411 offline",fontSize=9,fillColor=colors.HexColor("#924f19")))
    from reportlab import rl_config
    rl_config.invariant=1
    # Embed a portable TrueType face rather than relying on a PDF reader's base fonts.
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import reportlab
    face=Path(reportlab.__file__).parent/"fonts/Vera.ttf"
    pdfmetrics.registerFont(TTFont("TraceSans",str(face)))
    chart.xValueAxis.labels.fontName=chart.yValueAxis.labels.fontName="TraceSans"
    for obj in d.contents[1:]:
        obj.fontName="TraceSans"
    renderPDF.drawToFile(d,str(dest))
