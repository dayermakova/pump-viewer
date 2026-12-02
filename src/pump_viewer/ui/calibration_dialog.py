"""Modal calibration view independent of the VTK renderer."""
from io import BytesIO
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,
                               QPushButton,QFileDialog,QScrollArea,QSpinBox)
from pump_viewer.io.observations.calibration import calibrate,render,export


class CalibrationDialog(QDialog):
    def __init__(self,parent=None,*,project='',pmwin=False,observations='',obs='',time=None,layer=1,site=''):
        super().__init__(parent); self.setWindowTitle('Head calibration'); self.resize(1000,800)
        layout=QVBoxLayout(self); self.result=None
        self.format=QComboBox(); self.format.addItems(['MF6','PMWIN']); self.format.setCurrentIndex(int(pmwin)); layout.addWidget(self.format)
        def entry(label,value,browse=None):
            row=QHBoxLayout(); row.addWidget(QLabel(label)); edit=QLineEdit(str(value)); row.addWidget(edit)
            if browse:
                b=QPushButton('Browse…'); row.addWidget(b)
                def choose():
                    if browse=='project' and self.format.currentText()=='PMWIN': path=QFileDialog.getExistingDirectory(self,label)
                    else: path,_=QFileDialog.getOpenFileName(self,label)
                    if path: edit.setText(path)
                b.clicked.connect(choose)
            layout.addLayout(row); return edit
        self.project=entry('Project',project,'project'); self.observations=entry('Measured CSV',observations,'file'); self.obs=entry('MF6 calculated OBS CSV (optional)',obs,'file')
        self.time=entry('Map TOTIM (blank only for single time)', '' if time is None else time); self.site=entry('Series site (blank = first)',site)
        self.layer=QSpinBox(); self.layer.setRange(1,100000); self.layer.setValue(layer); layout.addWidget(QLabel('Map layer')); layout.addWidget(self.layer)
        self.plot=QComboBox(); self.plot.addItems(['scatter','map','timeseries']); layout.addWidget(self.plot)
        b=QPushButton('Calculate / refresh'); b.clicked.connect(self.refresh); layout.addWidget(b)
        self.summary=QLabel('Choose measured CSV and project.'); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        self.image=QLabel(); scroll=QScrollArea(); scroll.setWidget(self.image); scroll.setWidgetResizable(True); layout.addWidget(scroll,1)
        self.save=QPushButton('Export PNG + JSON + CSV'); self.save.setEnabled(False); self.save.clicked.connect(self.save_result); layout.addWidget(self.save)
        self.plot.currentTextChanged.connect(self.draw)
        self.time.editingFinished.connect(self.draw)
        self.site.editingFinished.connect(self.draw)
        self.layer.valueChanged.connect(self.draw)

    def options(self):
        return dict(time=float(self.time.text()) if self.time.text().strip() else None,layer=self.layer.value(),site=self.site.text().strip() or None)

    def refresh(self):
        self.result=None; self.save.setEnabled(False); self.image.clear()
        try:
            self.result=calibrate(self.project.text(),self.observations.text(),pmwin=self.format.currentText()=='PMWIN',obs=self.obs.text().strip() or None)
            self.save.setEnabled(True); self.draw()
        except Exception as e: self.summary.setText(f'Calibration error: {e}')

    def draw(self,*_):
        if self.result is None: return
        self.image.clear()
        try:
            b=BytesIO(); render(self.result,self.plot.currentText(),b,**self.options()); p=QPixmap(); p.loadFromData(b.getvalue(),'PNG'); self.image.setPixmap(p)
            self.summary.setText(' | '.join(f'{k}: {v:.6g}' if v is not None else f'{k}: N/A' for k,v in self.result.metadata['statistics'].items())+f" | excluded: {self.result.metadata['excluded']}")
        except Exception as e: self.summary.setText(f'Plot error: {e}')

    def save_result(self):
        if self.result is None: return
        path=QFileDialog.getExistingDirectory(self,'Export calibration')
        if path:
            try: export(self.result,path,**self.options())
            except Exception as e: self.summary.setText(f'Export error: {e}')
