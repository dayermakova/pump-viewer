"""Contour/GIS window shared by DIS, DISV and PMWIN, using an Agg worker."""
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtWidgets import (QApplication,QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QSpinBox,QPushButton,QCheckBox,QFileDialog,QScrollArea,QSplitter,QFormLayout,QSizePolicy)
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from .disv_dialog import FitImage
from .background import LoadDialog
from pump_viewer import gis_cli


class GISDialog(QDialog):
    def __init__(self,parent=None,*,args=None,project='',pmwin=False,disv=False,baseline='',kind='head',component='',layer=1,time=None):
        super().__init__(parent)
        self.setWindowTitle('Contours and GIS export'); self.resize(1100,680)
        screen=self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area=screen.availableGeometry(); self.resize(min(1100,area.width()-40),min(680,area.height()-70))
        a=args or SimpleNamespace(modflow=None if pmwin else project,pmwin=project if pmwin else None,disv=disv,baseline=baseline,kind=kind,component=component,layer=layer,totim=time)
        outer=QVBoxLayout(self); self.splitter=QSplitter(Qt.Orientation.Horizontal); outer.addWidget(self.splitter)
        left=QWidget(); left.setMinimumWidth(210); left_layout=QVBoxLayout(left); left_layout.setContentsMargins(0,0,0,0); self.splitter.addWidget(left)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn); left_layout.addWidget(scroll,1)
        panel=QWidget(); scroll.setWidget(panel); form=QFormLayout(panel); form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows); form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.format=QComboBox(); self.format.addItems(['Structured MODFLOW (DIS)','MF6 DISV','PMWIN']); self.format.setCurrentIndex(2 if a.pmwin else (1 if a.disv else 0)); form.addRow('Grid',self.format)
        def entry(label,key,default='',browse=None):
            v=getattr(a,key,None); e=QLineEdit(str(v if v is not None else default)); e.setMinimumWidth(0); e.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); e.setToolTip(e.text()); e.textChanged.connect(e.setToolTip); e.setCursorPosition(0)
            if browse:
                row=QHBoxLayout(); row.addWidget(e); b=QPushButton('…'); row.addWidget(b)
                def choose():
                    if browse=='project' and self.format.currentIndex()==2: path=QFileDialog.getExistingDirectory(self,label,e.text())
                    else: path,_=QFileDialog.getOpenFileName(self,label,e.text())
                    if path: e.setText(path); e.setCursorPosition(0)
                b.clicked.connect(choose); form.addRow(label,row)
            else: form.addRow(label,e)
            return e
        self.project=entry('Project','project',a.pmwin or a.modflow or '',browse='project')
        self.kind=QComboBox(); self.kind.addItems(['head','drawdown','concentration']); self.kind.setCurrentText(getattr(a,'kind','head')); form.addRow('Quantity',self.kind)
        self.layer=QSpinBox(); self.layer.setRange(1,100000); self.layer.setValue(getattr(a,'layer',1)); form.addRow('Layer',self.layer)
        self.time=entry('Saved TOTIM','totim'); self.baseline=entry('Baseline','baseline',browse='file'); self.base_time=entry('DISV baseline TOTIM','baseline_time'); self.component=entry('Component','component')
        self.step=entry('Contour step (blank = auto)','step'); self.levels=entry('Explicit levels','_levels',' '.join(map(str,getattr(a,'levels',None) or [])))
        self.crs=entry('CRS assignment if absent','crs'); self.georef=entry('PMWIN georef JSON','georef',browse='file')
        self.overlays=entry('GIS files (one per ; )','_overlays',';'.join(getattr(a,'overlay',[])))
        add=QPushButton('Add GIS files…'); add.clicked.connect(self._overlays); form.addRow(add)
        def check(label,key,default=False):
            c=QCheckBox(label); c.setChecked(bool(getattr(a,key,default))); form.addRow(c); return c
        self.native=check('Overlay already in model XY','overlay_native')
        self.no_labels=check('Hide contour labels','no_labels'); self.wgs84=check('WGS84 GeoJSON (pyproj)','wgs84')
        self.shp=check('Shapefile (optional)','shapefile'); self.tiff=check('GeoTIFF (optional)','geotiff')
        from importlib.util import find_spec
        for control,modules in [(self.shp,('shapefile','pyproj')),(self.tiff,('rasterio',)),(self.wgs84,('pyproj',))]:
            if not all(find_spec(m) is not None for m in modules):
                control.setChecked(False); control.setEnabled(False); control.setToolTip('Install pump-viewer[gis] to enable this output')
        self.resolution=entry('Raster cell size (m)','resolution')
        self.preview_button=QPushButton('Preview map'); self.preview_button.clicked.connect(self.refresh); left_layout.addWidget(self.preview_button)
        self.export_button=QPushButton('Export GIS files…'); self.export_button.clicked.connect(self.save); left_layout.addWidget(self.export_button)
        self.status=QLabel('Choose a project and saved layer/time.'); self.status.setWordWrap(True); outer.addWidget(self.status); panel.setContentsMargins(0,0,0,12)
        self.image=FitImage(); self.splitter.addWidget(self.image); self.splitter.setStretchFactor(0,0); self.splitter.setStretchFactor(1,1); self.splitter.setSizes([350,750]); self.splitter.setChildrenCollapsible(False)
    def _overlays(self):
        files,_=QFileDialog.getOpenFileNames(self,'GIS overlays','','GIS (*.shp *.geojson *.json);;All files (*)')
        if files: self.overlays.setText(';'.join([s for s in [self.overlays.text(),*files] if s]))
    def options(self,out=None):
        val=lambda e:e.text().strip() or None
        number=lambda e:float(val(e)) if val(e) is not None else None
        pmwin=self.format.currentIndex()==2; project=val(self.project)
        if not project: raise ValueError('Select a project')
        kind=self.kind.currentText()
        return SimpleNamespace(modflow=None if pmwin else project,pmwin=project if pmwin else None,disv=self.format.currentIndex()==1,kind=kind,layer=self.layer.value(),totim=number(self.time),baseline=val(self.baseline) if kind=="drawdown" else None,baseline_time=number(self.base_time) if kind=="drawdown" and self.format.currentIndex()==1 else None,component=val(self.component) if kind=="concentration" else None,step=number(self.step),levels=[float(v) for v in self.levels.text().split()] or None,georef=val(self.georef),crs=val(self.crs),overlay=[s.strip() for s in self.overlays.text().split(';') if s.strip()],overlay_native=self.native.isChecked(),no_labels=self.no_labels.isChecked(),wgs84=self.wgs84.isChecked(),shapefile=self.shp.isChecked(),geotiff=self.tiff.isChecked(),resolution=number(self.resolution),grid=True,export=out)
    def _run(self,operation):
        dialog=LoadDialog(self,operation,lambda result:None)
        try: return dialog.load()
        finally: dialog.deleteLater()
    def refresh(self):
        self.image.clear()
        try:
            a=self.options(); result=self._run(lambda:gis_cli.preview(a))
            if result is None: self.status.setText('Cancelled'); return
            raw,meta=result; pix=QPixmap(); pix.loadFromData(raw,'PNG'); self.image.set_image(pix)
            self.time.setText(str(meta['totim'])); self.status.setText(f"{meta['contour_features']} lines | {meta['valid_cells']} valid cells | CRS: {meta['crs'] or 'local / unknown'}")
        except Exception as e: self.status.setText('GIS error: '+str(e))
    def save(self):
        out=QFileDialog.getExistingDirectory(self,'Export GIS files')
        if not out: return
        try:
            a=self.options(out); result=self._run(lambda:gis_cli.export(a))
            self.status.setText('Export complete: '+out if result is not None else 'Cancelled (check partial files)')
        except Exception as e: self.status.setText('GIS error: '+str(e))
