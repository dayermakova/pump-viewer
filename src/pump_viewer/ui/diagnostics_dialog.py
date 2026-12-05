"""Responsive diagnostic viewer with a layer/flag map and problem tables."""
from io import BytesIO
from types import SimpleNamespace
import json
from pathlib import Path
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QSpinBox,QPushButton,QFileDialog,QSplitter,QTableWidget,QTableWidgetItem,QTabWidget,QHeaderView,QAbstractItemView)
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from .disv_dialog import FitImage
from .background import LoadDialog
from pump_viewer.io.diagnostics.engine import FLAGS,figure
from pump_viewer.diagnose_cli import evaluate_args


class DiagnosticsDialog(QDialog):
    def __init__(self,parent=None,*,args=None,project='',pmwin=False,disv=False,layer=1,time=None):
        super().__init__(parent); self.setWindowTitle('Model Diagnostics'); self.resize(1050,680)
        a=args or SimpleNamespace(modflow=None if pmwin else project,pmwin=project if pmwin else None,disv=disv,layer=layer,totim=time)
        self.args=a; self.result=None; outer=QVBoxLayout(self); row=QHBoxLayout(); outer.addLayout(row)
        self.format=QComboBox(); self.format.addItems(['MF6 DIS','MF6 DISV','PMWIN']); self.format.setCurrentIndex(2 if a.pmwin else 1 if a.disv else 0); row.addWidget(self.format)
        self.project=QLineEdit(a.pmwin or a.modflow or ''); self.project.setToolTip(self.project.text()); self.project.textChanged.connect(self.project.setToolTip); row.addWidget(self.project,1)
        browse=QPushButton('Browse…'); browse.clicked.connect(self.browse); row.addWidget(browse)
        row=QHBoxLayout(); outer.addLayout(row); row.addWidget(QLabel('Layer')); self.layer=QSpinBox(); self.layer.setRange(1,100000); self.layer.setValue(a.layer); row.addWidget(self.layer)
        def field(label,value):
            row.addWidget(QLabel(label)); e=QLineEdit('' if value is None else str(value)); e.setMaximumWidth(110); row.addWidget(e); return e
        self.time=field('TOTIM',a.totim); self.gradient=field('Gradient',getattr(a,'gradient',1.)); self.discrepancy=field('Balance %',getattr(a,'discrepancy',1.)); self.outer=field('Outer change',getattr(a,'outer',.001))
        self.refresh_button=QPushButton('Analyze'); self.refresh_button.clicked.connect(self.refresh); row.addWidget(self.refresh_button)
        row=QHBoxLayout(); outer.addLayout(row); self.hdry=field('HDRY override',getattr(a,'hdry',None)); self.hnoflo=field('HNOFLO override',getattr(a,'hnoflo',None)); row.addStretch(1)
        row=QHBoxLayout(); outer.addLayout(row)
        row.addWidget(QLabel('Listing files')); self.listing=QLineEdit(';'.join(getattr(a,'listing',[]) or [])); self.listing.setPlaceholderText('Auto, or paths separated by ;'); row.addWidget(self.listing,1)
        row.addWidget(QLabel('IMS CSV')); self.csv=QLineEdit(';'.join(getattr(a,'ims_csv',[]) or [])); self.csv.setPlaceholderText('Auto, or paths separated by ;'); row.addWidget(self.csv,1)
        split=QSplitter(Qt.Orientation.Horizontal); outer.addWidget(split,1); self.tabs=QTabWidget(); split.addWidget(self.tabs)
        self.cells=QTableWidget(); self.budget=QTableWidget(); self.solver=QTableWidget(); self.iterations=QTableWidget()
        for widget,name in [(self.cells,'Cells'),(self.budget,'Budget steps'),(self.solver,'Solver'),(self.iterations,'Solver steps')]:
            widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.tabs.addTab(widget,name)
        from PySide6.QtWidgets import QWidget
        right=QWidget(); layout=QVBoxLayout(right); self.flag=QComboBox(); self.flag.addItems(['all',*FLAGS]); self.flag.currentTextChanged.connect(self.update_map); layout.addWidget(self.flag); self.image=FitImage(); layout.addWidget(self.image,1); split.addWidget(right); split.setSizes([480,570]); split.setChildrenCollapsible(False)
        self.status=QLabel('Choose saved model results.'); self.status.setWordWrap(True); outer.addWidget(self.status)
        b=QPushButton('Save JSON…'); b.clicked.connect(self.save); outer.addWidget(b)
    def browse(self):
        if self.format.currentIndex()==2: path=QFileDialog.getExistingDirectory(self,'PMWIN project',self.project.text())
        else: path,_=QFileDialog.getOpenFileName(self,'Model namefile',self.project.text())
        if path: self.project.setText(path)
    def options(self):
        p=self.project.text().strip()
        if not p: raise ValueError('Select a project')
        return SimpleNamespace(modflow=p if self.format.currentIndex()!=2 else None,pmwin=p if self.format.currentIndex()==2 else None,disv=self.format.currentIndex()==1,layer=self.layer.value(),totim=float(self.time.text()) if self.time.text().strip() else None,gradient=float(self.gradient.text()),discrepancy=float(self.discrepancy.text()),outer=float(self.outer.text()),listing=[x.strip() for x in self.listing.text().split(';') if x.strip()],ims_csv=[x.strip() for x in self.csv.text().split(';') if x.strip()],georef=getattr(self.args,'georef',None),hdry=float(self.hdry.text()) if self.hdry.text().strip() else None,hnoflo=float(self.hnoflo.text()) if self.hnoflo.text().strip() else None)
    def table(self,w,rows,keys):
        # JSON retains all rows; GUI caps rendering cost for large grids.
        rows=rows[:5000]; w.clear(); w.setColumnCount(len(keys)); w.setHorizontalHeaderLabels(keys); w.setRowCount(len(rows))
        for i,r in enumerate(rows):
            for j,k in enumerate(keys):
                v=r.get(k); text=', '.join(v) if isinstance(v,list) else '' if v is None else f'{v:.6g}' if isinstance(v,float) else str(v)
                w.setItem(i,j,QTableWidgetItem(text))
        w.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    def refresh(self):
        self.result=None; self.image.clear()
        try:
            a=self.options(); dialog=LoadDialog(self,lambda:evaluate_args(a),lambda r:None)
            try: self.result=dialog.load()
            finally: dialog.deleteLater()
            if self.result is None: self.status.setText('Cancelled'); return
            m=self.result[0]; self.time.setText(str(m['totim'])); ids=['cell2d'] if m['grid']=='DISV' else ['row','column']; self.table(self.budget,m['budget_steps'],['kper','kstp','totim','percent_discrepancy','status','source']); self.table(self.solver,m['solver']['findings'],['severity','file','kstp','kper','message']); self.table(self.iterations,m['solver']['steps'],['series','metric','kstp','kper','totim','value']); self.update_map()
            self.status.setText(f"{len(m['issues'])} flagged cells (table up to 5000, warnings first); {sum(r['flagged'] for r in m['budget_steps'])} budget warnings; {len(m['solver']['findings'])} solver findings. Above-top heads may be normal in confined aquifers. {len(m['budget_steps'])} budget steps; {len(m['solver']['steps'])} solver steps.")
        except Exception as e: self.status.setText('Diagnostics error: '+str(e))
    def update_map(self,*_):
        if self.result is None: return
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        m=self.result[0]; flag=self.flag.currentText()
        issues=[r for r in m['issues'] if flag=='all' or flag in r['flags']]
        issues.sort(key=lambda r:({'error':0,'warning':1,'info':2}.get(r['severity'],3),r['layer']!=self.layer.value()))
        ids=['cell2d'] if m['grid']=='DISV' else ['row','column']
        self.table(self.cells,issues,['layer',*ids,'severity','flags','head','gradient'])
        f=figure(self.result,flag); stream=BytesIO(); FigureCanvasAgg(f).print_png(stream); f.clear(); pix=QPixmap(); pix.loadFromData(stream.getvalue(),'PNG'); self.image.set_image(pix)
    def save(self):
        if self.result is None: return
        path,_=QFileDialog.getSaveFileName(self,'Diagnostics JSON','diagnostics.json','JSON (*.json)')
        if path: Path(path).write_text(json.dumps(self.result[0],indent=2,allow_nan=False)+'\n',encoding='utf-8')
