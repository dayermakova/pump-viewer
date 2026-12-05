"""Independent MODPATH tabbed viewer, using Qt-hosted Matplotlib figures."""
from types import SimpleNamespace
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QPushButton,QFileDialog,QScrollArea,QSplitter,QTabWidget)
from PySide6.QtCore import Qt
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from matplotlib.figure import Figure
from pump_viewer.io.modpath import analysis as m


class ModpathDialog(QDialog):
    def __init__(self,parent=None,*,args=None,project=''):
        super().__init__(parent); self.setWindowTitle('MODPATH 7 — particle tracks'); self.resize(1050,680)
        a=args or SimpleNamespace(modflow=project); self.data=None; self.grid=None
        outer=QVBoxLayout(self); splitter=QSplitter(Qt.Orientation.Horizontal); outer.addWidget(splitter)
        controls=QWidget(); form=QVBoxLayout(controls); scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(controls); splitter.addWidget(scroll)
        def entry(label,key,default='',browse=False):
            form.addWidget(QLabel(label)); value=getattr(a,key,None); edit=QLineEdit(str(default if value is None else value)); row=QHBoxLayout(); row.addWidget(edit)
            if browse:
                button=QPushButton('…'); row.addWidget(button)
                def choose():
                    path,_=QFileDialog.getOpenFileName(self,label,edit.text())
                    if path: edit.setText(path)
                button.clicked.connect(choose)
            form.addLayout(row); return edit
        self.pathline=entry('Pathline file','pathline',browse=True); self.endpoint=entry('Endpoint file','endpoint',browse=True); self.timeseries=entry('Timeseries file','timeseries',browse=True); self.project=entry('Optional MF6 grid (mfsim.nam)','modflow',project,True)
        def combo(label,values,key):
            form.addWidget(QLabel(label)); c=QComboBox(); c.addItems(values); c.setCurrentText(getattr(a,key,None) or values[0]); form.addWidget(c); return c
        self.source=combo('Track source',['pathline','timeseries'],'source'); self.coordinates=combo('File XY coordinates',['local','world'],'coordinates'); self.direction=combo('Tracking direction',['auto','forward','backward'],'direction')
        self.unit=entry('Time units','time_unit','model time units'); self.well=entry('Well cell node (one-based)','well_node'); self.groups=entry('Groups (space-separated)','unused_groups',' '.join(map(str,getattr(a,'groups',[])))); self.statuses=entry('Endpoint status codes (optional)','unused_statuses',' '.join(map(str,getattr(a,'statuses',[])))); self.levels=entry('Isochrone times (space-separated)','unused_levels',' '.join(map(str,getattr(a,'isochrones',[]))))
        refresh=QPushButton('Load / refresh'); refresh.clicked.connect(self.refresh); form.addWidget(refresh); export=QPushButton('Export PNG / CSV / JSON'); export.clicked.connect(self.export); form.addWidget(export); form.addStretch(1)
        self.tabs=QTabWidget(); splitter.addWidget(self.tabs); splitter.setStretchFactor(1,1); splitter.setSizes([320,730]); self.summary=QLabel(); self.summary.setWordWrap(True); outer.addWidget(self.summary)
        for name in ('Map','3D'):
            self.tabs.addTab(self._panel(Figure()),name)
    def _panel(self,figure):
        panel=QWidget(); layout=QVBoxLayout(panel); canvas=FigureCanvasQTAgg(figure); layout.addWidget(NavigationToolbar2QT(canvas,panel)); layout.addWidget(canvas,1); return panel
    def refresh(self):
        self.data=None
        try:
            self.times=tuple(map(float,self.levels.text().split())); self.time_unit=self.unit.text().strip() or 'model time units'; self.coord=self.coordinates.currentText(); direction=self.direction.currentText()
            self.data=m.load(pathline=self.pathline.text() or None,timeseries=self.timeseries.text() or None,endpoint=self.endpoint.text() or None,source='timeseries' if self.timeseries.text() and not self.pathline.text() else self.source.currentText(),groups=list(map(int,self.groups.text().split())),statuses=list(map(int,self.statuses.text().split())),well_node=int(self.well.text()) if self.well.text().strip() else None,direction=None if direction=='auto' else direction)
            self.grid=m.model_grid(self.project.text()) if self.project.text().strip() else None
            figures=[m.figure(self.data,self.times,self.time_unit,grid=self.grid,coordinates=self.coord,three=three) for three in (False,True)]
            selected=self.tabs.currentIndex()
            for i,(name,fig) in enumerate(zip(('Map','3D'),figures)):
                old=self.tabs.widget(i); self.tabs.removeTab(i); old.deleteLater(); self.tabs.insertTab(i,self._panel(fig),name)
            self.tabs.setCurrentIndex(selected)
            r=m.report(self.data,self.times,self.time_unit); self.summary.setText(f"Particles: {r['particles']} | Groups: {r['groups']} | Travel time: {r['travel_time']} | Sampled isochrones, not continuous capture boundaries")
        except Exception as e:
            self.data=None; self.summary.setText(f'MODPATH error: {e}')
    def export(self):
        if self.data is None: return
        out=QFileDialog.getExistingDirectory(self,'Export MODPATH results')
        if out:
            try: m.export(self.data,self.times,self.time_unit,out,grid=self.grid,coordinates=self.coord)
            except Exception as e: self.summary.setText(f'Export error: {e}')
