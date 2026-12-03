from pump_viewer.ui.report_dialog import ReportDialog
from pump_viewer.ui.gis_dialog import GISDialog


def test_report_options(qtbot,tmp_path):
    d=ReportDialog(project='model/mfsim.nam',disv=True,layer=2,time=11); qtbot.addWidget(d)
    d.line.setText('0 1 4 1'); d.zones.setText('zones.csv'); a=d.options(str(tmp_path/'report.pdf'))
    assert a.disv and a.layer==2 and a.totim==11 and a.section_line==[0,1,4,1] and a.zones=='zones.csv'


def test_gis_project_tooltip_and_scroll(qtbot):
    path='/example/model/very-long-path/to/mfsim.nam'; d=GISDialog(project=path); qtbot.addWidget(d); d.resize(1000,650); d.show()
    from PySide6.QtWidgets import QScrollArea
    scroll=d.findChild(QScrollArea); assert d.project.toolTip()==path and d.project.cursorPosition()==0
    scroll.ensureWidgetVisible(d.tiff); assert scroll.verticalScrollBar().maximum()>0
    assert d.image.width()>d.width()*.5
