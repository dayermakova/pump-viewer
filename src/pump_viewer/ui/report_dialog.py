"""Report options and responsive background PDF export."""
from types import SimpleNamespace
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QLineEdit,QComboBox,QSpinBox,QPushButton,QFileDialog,QLabel,QScrollArea,QWidget,QHBoxLayout,QSizePolicy
from .background import LoadDialog
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from pathlib import Path


class ReportDialog(QDialog):
    def __init__(self,parent=None,*,args=None,project='',pmwin=False,disv=False,baseline='',layer=1,time=None):
        super().__init__(parent); self.setWindowTitle('Engineering PDF report'); self.resize(690,620)
        a=args or SimpleNamespace(modflow=None if pmwin else project,pmwin=project if pmwin else None,disv=disv,baseline=baseline,layer=layer,totim=time)
        outer=QVBoxLayout(self); scroll=QScrollArea(); scroll.setWidgetResizable(True); outer.addWidget(scroll); panel=QWidget(); scroll.setWidget(panel); form=QFormLayout(panel); form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow); form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.format=QComboBox(); self.format.addItems(['DIS','DISV','PMWIN']); self.format.setCurrentIndex(2 if a.pmwin else 1 if a.disv else 0); form.addRow('Grid',self.format)
        def entry(label,key,default='',browse=False):
            v=getattr(a,key,None); e=QLineEdit(str(default if v is None else v)); e.setMinimumWidth(0); e.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); e.setToolTip(e.text()); e.textChanged.connect(e.setToolTip); e.setCursorPosition(0)
            if browse:
                row=QHBoxLayout(); row.addWidget(e); b=QPushButton('Browse…'); row.addWidget(b)
                def choose():
                    if key=='project' and self.format.currentIndex()==2: path=QFileDialog.getExistingDirectory(self,label,e.text())
                    else: path,_=QFileDialog.getOpenFileName(self,label,e.text())
                    if path: e.setText(path); e.setCursorPosition(0)
                b.clicked.connect(choose); form.addRow(label,row)
            else: form.addRow(label,e)
            return e
        self.project=entry('Project','project',a.pmwin or a.modflow or '',True); self.layer=QSpinBox(); self.layer.setRange(1,100000); self.layer.setValue(a.layer); form.addRow('Layer',self.layer)
        self.time=entry('TOTIM (blank = last)','totim'); self.baseline=entry('Baseline (optional)','baseline',browse=True); self.base_time=entry('DISV baseline TOTIM','baseline_time'); self.zones=entry('Zones (optional)','zones',browse=True); self.obs=entry('Measurements CSV','observations',browse=True); self.obsout=entry('MF6 OBS CSV','obs_output',browse=True); self.site=entry('Observation site','site'); self.step=entry('Contour step','step'); self.row=entry('DIS / PMWIN section row','section_row'); self.line=entry('DISV section X1 Y1 X2 Y2','_line',' '.join(map(str,getattr(a,'section_line',None) or []))); self.georef=entry('PMWIN georef JSON','georef',browse=True); self.crs=entry('CRS assignment','crs'); self._overlay=list(getattr(a,'overlay',[])); self._native=bool(getattr(a,'overlay_native',False))
        self.status=QLabel('Choose inputs. Missing optional sections are explicitly documented.'); self.status.setWordWrap(True); outer.addWidget(self.status)
        self.button=QPushButton('Generate PDF…'); self.button.clicked.connect(self.save); outer.addWidget(self.button)
        self.open_pdf=QPushButton('Open saved PDF'); self.open_pdf.setEnabled(False); outer.addWidget(self.open_pdf)
        self._saved_pdf=None
        self.open_pdf.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._saved_pdf)) if self._saved_pdf else None)
        if self.baseline.text()=='@first-saved':
            self.baseline.setToolTip('First saved head state; relative change, not natural background')
            self.status.setText('Drawdown uses the first saved head state, not natural background. Measurements and zones are optional.')
    def options(self,out):
        val=lambda e:e.text().strip() or None
        number=lambda e:float(val(e)) if val(e) is not None else None
        project=val(self.project)
        if not project: raise ValueError('Select a project')
        pmwin=self.format.currentIndex()==2; disv=self.format.currentIndex()==1
        line=[float(s) for s in self.line.text().split()] or None
        if line is not None and len(line)!=4: raise ValueError('Section line needs four coordinates')
        return SimpleNamespace(modflow=None if pmwin else project,pmwin=project if pmwin else None,disv=disv,layer=self.layer.value(),totim=number(self.time),baseline=val(self.baseline),baseline_time=number(self.base_time),zones=val(self.zones),observations=val(self.obs),obs_output=val(self.obsout),site=val(self.site),step=number(self.step),section_row=int(val(self.row)) if val(self.row) else None,section_line=line,georef=val(self.georef),crs=val(self.crs),overlay=self._overlay,overlay_native=self._native,output=out)
    def save(self):
        out,_=QFileDialog.getSaveFileName(self,'Save engineering report',str(Path.home()/'report.pdf'),'PDF (*.pdf)')
        if not out: return
        if not out.lower().endswith('.pdf'): out+='.pdf'
        try:
            a=self.options(out)
            from pump_viewer.io.reports.engine import generate
            dlg=LoadDialog(self,lambda:generate(a),lambda result:None)
            try: result=dlg.load()
            finally: dlg.deleteLater()
            if result:
                self._saved_pdf=str(Path(out).absolute()); self.open_pdf.setEnabled(True)
            self.status.setText(f"Report saved: {out} ({result['pages']} pages)" if result else 'Cancelled (check output directory)')
        except Exception as e: self.status.setText('Report error: '+str(e))
