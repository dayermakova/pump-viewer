"""Synchronous DISV viewer, independent from the structured VTK controller."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import tempfile
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QSpinBox,QPushButton,QFileDialog,QScrollArea,QWidget,QSplitter,QSizePolicy)
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pump_viewer.io.modflow import disv as d


class FitImage(QLabel):
    """Keep the source pixmap; display it at the actual available canvas size."""
    def __init__(self):
        super().__init__(); self._original=QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(120,100)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
    def set_image(self,pix):
        self._original=pix; self._fit()
    def clear(self):
        self._original=QPixmap(); super().clear()
    def _fit(self):
        if not self._original.isNull():
            super().setPixmap(self._original.scaled(self.contentsRect().size(),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
    def resizeEvent(self,event):
        super().resizeEvent(event); self._fit()


class DisvDialog(QDialog):
    def __init__(self,parent=None,*,args=None,project=''):
        super().__init__(parent); self.setWindowTitle('MODFLOW 6 DISV — polygon viewer'); self.resize(1050,680)
        screen=self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area=screen.availableGeometry(); self.resize(min(1050,max(320,area.width()-40)),min(680,max(280,area.height()-70)))
        a=args or SimpleNamespace(modflow=project); self.grb=getattr(a,'grb',None); self._plot=None
        outer=QVBoxLayout(self)
        self.splitter=QSplitter(Qt.Orientation.Horizontal); outer.addWidget(self.splitter,1)
        controls=QWidget(); layout=QVBoxLayout(controls)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(controls)
        scroll.setMinimumWidth(210); self.splitter.addWidget(scroll)
        def entry(label,key,default='',browse=False):
            layout.addWidget(QLabel(label)); row=QHBoxLayout(); edit=QLineEdit(str(getattr(a,key,None) if getattr(a,key,None) is not None else default)); row.addWidget(edit)
            if browse:
                b=QPushButton('Browse…'); row.addWidget(b)
                def choose():
                    path,_=QFileDialog.getOpenFileName(self,label,edit.text());
                    if path: edit.setText(path)
                b.clicked.connect(choose)
            layout.addLayout(row); return edit
        self.project=entry('DISV mfsim.nam','modflow',project,True); self.other=entry('Scenario B (optional)','compare','',True)
        self.base=entry('Reference A (drawdown)','baseline','',True); self.base_b=entry('Reference B (comparison)','baseline_b','',True); self.base_time=entry('Reference TOTIM (optional)','baseline_time')
        self.kind=QComboBox(); self.kind.addItems(['head','drawdown','concentration']); self.kind.setCurrentText(getattr(a,'kind','head')); layout.addWidget(self.kind)
        self.time=entry('Saved TOTIM (blank = first)','totim'); self.layer=QSpinBox(); self.layer.setRange(1,100000); self.layer.setValue(getattr(a,'layer',1)); layout.addWidget(self.layer)
        self.line=entry('Section X1 Y1 X2 Y2','line',' '.join(map(str,getattr(a,'section_line',None) or []))); self.xy=entry('Probe X Y','xy',' '.join(map(str,getattr(a,'probe',None) or []))); self.zones=entry('Zones CSV/NPY','zones','',True); self.obs=entry('Measurements CSV','observations','',True); self.obsout=entry('MF6 OBS output (optional)','obs_output','',True); self.site=entry('Observation site (optional)','site'); self.component=entry('GWT component (optional)','component')
        self.view=QComboBox(); self.view.addItems(['Map','Section','3D','Zone Budget','Zone Budget table','Calibration map','Calibration scatter','Calibration timeseries']); layout.addWidget(self.view)
        if getattr(a,'section_line',None): self.view.setCurrentText('Section')
        if getattr(a,'zones',None): self.view.setCurrentText('Zone Budget')
        if getattr(a,'observations',None): self.view.setCurrentText('Calibration map')
        refresh=QPushButton('Refresh / open selected view'); refresh.clicked.connect(self.refresh); layout.addWidget(refresh)
        self.summary=QLabel(); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        layout.addStretch(1)
        self.image=FitImage(); self.splitter.addWidget(self.image)
        self.splitter.setStretchFactor(0,0); self.splitter.setStretchFactor(1,1)
        self.splitter.setSizes([320,730]); self.splitter.setChildrenCollapsible(False)
    def refresh(self):
        self.image.clear(); self.summary.clear()
        try:
            with d.Project(self.project.text(),self.grb) as p:
                kind=self.kind.currentText(); time=float(self.time.text()) if self.time.text().strip() else p.source(kind).time_axis.by_index(0).totim; layer=self.layer.value(); view=self.view.currentText()
                if not 1<=layer<=p.grid.shape[0]: raise ValueError('Layer outside grid')
                self.time.setText(str(time)); unit='model units (mass/volume)' if kind=='concentration' else 'm'; title=f'DISV {kind} | {time:g} {p.unit.value}'
                if view.startswith('Zone Budget'):
                    from pump_viewer.io.budget.zonebudget import render
                    r=d.zonebudget(p,self.zones.text(),time); buf=BytesIO(); render(r,buf); self.summary.setText(str(r['totals']))
                    if view.endswith('table'):
                        from matplotlib.figure import Figure
                        fig=Figure(figsize=(11,max(4,.32*(len(r['components'])+len(r['transfers'])+4))),layout='constrained'); ax=fig.add_subplot(); ax.axis('off')
                        rows=[[str(x['zone']),x['component'],f"{x['inflow']:.6g}",f"{x['outflow']:.6g}",f"{x['net']:.6g}"] for x in r['components']]
                        rows += [[str(x['from_zone']),f"→ zone {x['to_zone']}",'',f"{x['rate']:.6g}",''] for x in r['transfers']]
                        table=ax.table(cellText=rows,colLabels=['Zone','Component / transfer','IN','OUT','Net'],loc='center'); table.auto_set_font_size(False); table.set_fontsize(9); table.scale(1,1.3); buf=BytesIO(); d.png(fig,buf)
                    self._image(buf.getvalue()); return
                if view.startswith('Calibration'):
                    rows,m=d.calibration(p,self.obs.text(),self.obsout.text() or None)
                    with tempfile.TemporaryDirectory() as tmp:
                        d.export_calibration(p,rows,m,tmp,time,layer,self.site.text() or None); self._image((Path(tmp)/(view.split()[-1]+'.png')).read_bytes())
                    self.summary.setText(str(m['statistics'])); return
                if self.component.text().strip() and (kind!='concentration' or self.component.text().strip()!=p.component): raise ValueError('Unknown component or quantity')
                bt=float(self.base_time.text()) if self.base_time.text().strip() else None; base=self.base.text() or None
                if self.other.text().strip():
                    with d.Project(self.other.text()) as q: v=d.compare(p,q,kind,time,base,self.base_b.text() or None,bt,self.component.text() or None)
                    title+=' | B − A'
                else: v=p.values(kind,time,base,bt)
                text=str(d.stats(v[layer-1]))+' | Saved TOTIM: '+', '.join(f'{x.totim:g}' for x in p.source(kind).time_axis.points[:30])
                if self.xy.text().strip():
                    i=p.grid.locate(*map(float,self.xy.text().split())); text+=f' | Cell2D {i+1}: {v[layer-1,i]}'
                self.summary.setText(text)
                if view=='3D':
                    import pyvista as pv
                    # Native interactive VTK window, blocking until closed; no retained observer.
                    plot=pv.Plotter()
                    try:
                        kw=dict(cmap='viridis',scalar_bar_args={'title':unit})
                        if self.other.text().strip() or kind=='drawdown':
                            lim=float(d.np.max(d.np.abs(v.compressed()))) or 1.; kw.update(cmap='RdBu_r',clim=(-lim,lim))
                        plot.add_mesh(d.mesh(p.grid,v),scalars='value',show_edges=True,**kw); plot.show()
                    finally: plot.close()
                    return
                fig=d.figure_section(p.grid,v,list(map(float,self.line.text().split())),title,unit,bool(self.other.text().strip()) or kind=='drawdown') if view=='Section' else d.figure_map(p.grid,v[layer-1],title,unit,bool(self.other.text().strip()) or kind=='drawdown')
                buf=BytesIO(); d.png(fig,buf); self._image(buf.getvalue())
        except Exception as e: self.summary.setText(f'DISV error: {e}')
    def _image(self,data):
        pix=QPixmap(); pix.loadFromData(data,'PNG'); self.image.set_image(pix)
