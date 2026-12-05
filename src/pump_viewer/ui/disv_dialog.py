"""DISV viewer: background numerical work and Agg rendering; Qt on GUI thread."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from contextlib import ExitStack
from threading import Event
from functools import partial
from pump_viewer.analysis.work import checkpoint
from .background import Job
import tempfile
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QSpinBox,QPushButton,QFileDialog,QScrollArea,QWidget,QSplitter,QSizePolicy,QProgressBar)
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt, Slot, QThreadPool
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
        self.session=Session(); self._job=None; self._cancel=None; self._close_pending=False
        self.lod_cells=getattr(a,"lod_cells",None) or 100000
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
        self.controls=controls
        self.refresh_button=QPushButton('Refresh / open selected view'); self.refresh_button.clicked.connect(self.refresh); layout.addWidget(self.refresh_button)
        self.gis_button=QPushButton('Contours / GIS'); self.gis_button.clicked.connect(self.open_gis); layout.addWidget(self.gis_button)
        self.report_button=QPushButton('PDF Report'); self.report_button.clicked.connect(self.open_report); layout.addWidget(self.report_button)
        self.diag_button=QPushButton('Diagnostics'); self.diag_button.clicked.connect(self.open_diagnostics); layout.addWidget(self.diag_button)
        self.run_button=QPushButton('Run MODFLOW'); self.run_button.clicked.connect(self.open_run); layout.addWidget(self.run_button)
        self.reload_button=QPushButton('Reload model from disk'); self.reload_button.clicked.connect(self.reload); layout.addWidget(self.reload_button)
        self.cancel_button=QPushButton('Cancel'); self.cancel_button.setEnabled(False); self.cancel_button.clicked.connect(self.cancel); layout.addWidget(self.cancel_button)
        self.progress=QProgressBar(); self.progress.setRange(0,0); self.progress.hide(); layout.addWidget(self.progress)
        self.summary=QLabel(); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        layout.addStretch(1)
        self.image=FitImage(); self.splitter.addWidget(self.image)
        self.splitter.setStretchFactor(0,0); self.splitter.setStretchFactor(1,1)
        self.splitter.setSizes([320,730]); self.splitter.setChildrenCollapsible(False)
    def open_diagnostics(self):
        from .diagnostics_dialog import DiagnosticsDialog
        try:
            dialog=DiagnosticsDialog(self,project=self.project.text(),disv=True,layer=self.layer.value(),time=float(self.time.text()) if self.time.text().strip() else None); dialog.exec(); dialog.deleteLater()
        except Exception as e: self.summary.setText("Diagnostics error: "+str(e))

    def open_run(self):
        from .run_dialog import RunDialog
        dialog=RunDialog(self,project=self.project.text()); dialog.exec(); dialog.deleteLater()

    def open_report(self):
        from .report_dialog import ReportDialog
        try:
            a=SimpleNamespace(modflow=self.project.text(),pmwin=None,disv=True,baseline=self.base.text() or None,baseline_time=float(self.base_time.text()) if self.base_time.text().strip() else None,layer=self.layer.value(),totim=float(self.time.text()) if self.time.text().strip() else None,zones=self.zones.text(),observations=self.obs.text(),obs_output=self.obsout.text(),site=self.site.text(),section_line=[float(x) for x in self.line.text().split()])
            dialog=ReportDialog(self,args=a); dialog.exec(); dialog.deleteLater()
        except Exception as e: self.summary.setText('Report error: '+str(e))

    def open_gis(self):
        from .gis_dialog import GISDialog
        from types import SimpleNamespace
        try:
            a=SimpleNamespace(modflow=self.project.text(),pmwin=None,disv=True,kind=self.kind.currentText(),layer=self.layer.value(),totim=float(self.time.text()) if self.time.text().strip() else None,baseline=self.base.text() or None,baseline_time=float(self.base_time.text()) if self.base_time.text().strip() else None,component=self.component.text() or None)
            dialog=GISDialog(self,args=a); dialog.exec(); dialog.deleteLater()
        except Exception as e: self.summary.setText('GIS error: '+str(e))

    def refresh(self):
        if self._job is not None: return
        self.image.clear(); self.summary.setText('Loading…')
        args={k:getattr(self,k).text() for k in ('project','other','base','base_b','base_time','time','line','xy','zones','obs','obsout','site','component')}
        args.update(grb=self.grb,kind=self.kind.currentText(),layer=self.layer.value(),view=self.view.currentText(),lod_cells=self.lod_cells)
        self._cancel=Event(); self._set_busy(True)
        self._job=Job(partial(render_request,self.session,SimpleNamespace(**args)),self._cancel)
        self._job.signals.progress.connect(self._progress,Qt.ConnectionType.QueuedConnection)
        self._job.signals.complete.connect(self._complete,Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self._job)
    def _set_busy(self,busy):
        for cls in (QLineEdit,QComboBox,QSpinBox,QPushButton):
            for widget in self.controls.findChildren(cls):
                if widget is not self.cancel_button: widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy); self.progress.setVisible(busy)
    def reload(self):
        if self._job is None:
            self.session.close(); self.refresh()
    @Slot(str)
    def _progress(self,text):
        if self._cancel is not None and not self._cancel.is_set(): self.summary.setText(text)
    @Slot()
    def cancel(self):
        if self._cancel is not None:
            self._cancel.set(); self.cancel_button.setEnabled(False); self.summary.setText('Cancelling at next safe checkpoint…')
    @Slot(object,str,bool)
    def _complete(self,result,error,cancelled):
        cancelled=cancelled or self._cancel.is_set()
        self._job=None; self._cancel=None; self._set_busy(False)
        if self._close_pending:
            self.session.close(); super().reject(); return
        if cancelled: self.summary.setText('Cancelled'); return
        if error: self.summary.setText('DISV error: '+error); return
        self.time.setText(str(result['time'])); self.summary.setText(result['summary'])
        if 'image' in result: self._image(result['image'])
        if 'mesh' in result:
            try:
                import pyvista as pv
                plot=pv.Plotter()
                try:
                    plot.add_mesh(result['mesh'],scalars='value',show_edges=False,**result['kwargs']); plot.show()
                finally: plot.close()
            except Exception as e: self.summary.setText(f'DISV error: {e}')
    def reject(self):
        if self._job is not None:
            self._close_pending=True; self.cancel()
        else:
            self.session.close(); super().reject()
    def closeEvent(self,event):
        if self._job is not None:
            self._close_pending=True; self.cancel(); event.ignore()
        else:
            self.session.close(); super().closeEvent(event)
    def _image(self,data):
        pix=QPixmap(); pix.loadFromData(data,'PNG'); self.image.set_image(pix)


class Session:
    """One cached read-only project; accessed by at most one worker at a time."""
    def __init__(self): self.stack=ExitStack(); self.key=None; self.project=None
    def open(self,path,grb):
        key=(path,grb)
        if key!=self.key:
            self.close()
            self.project=self.stack.enter_context(d.Project(path,grb)); self.key=key
        return self.project
    def close(self):
        self.stack.close(); self.key=None; self.project=None
    def __del__(self):
        try: self.close()
        except Exception: pass


def render_request(session,a):
    """No widgets here. Numerical results, PNG bytes and mesh data only."""
    checkpoint('Opening / reusing model…'); p=session.open(a.project,a.grb)
    kind=a.kind; time=float(a.time) if a.time.strip() else p.source(kind).time_axis.by_index(0).totim; layer=a.layer; view=a.view
    if not 1<=layer<=p.grid.shape[0]: raise ValueError('Layer outside grid')
    unit='model units (mass/volume)' if kind=='concentration' else 'm'; title=f'DISV {kind} | {time:g} {p.unit.value}'
    checkpoint('Reading selected saved time…')
    if view.startswith('Zone Budget'):
        from pump_viewer.io.budget.zonebudget import render
        r=d.zonebudget(p,a.zones,time); buf=BytesIO(); checkpoint('Rendering budget…'); render(r,buf)
        if view.endswith('table'):
            from matplotlib.figure import Figure
            fig=Figure(figsize=(11,max(4,.32*(len(r['components'])+len(r['transfers'])+4))),layout='constrained'); ax=fig.add_subplot(); ax.axis('off')
            rows=[[str(x['zone']),x['component'],f"{x['inflow']:.6g}",f"{x['outflow']:.6g}",f"{x['net']:.6g}"] for x in r['components']]
            rows += [[str(x['from_zone']),f"→ zone {x['to_zone']}",'',f"{x['rate']:.6g}",''] for x in r['transfers']]
            table=ax.table(cellText=rows,colLabels=['Zone','Component / transfer','IN','OUT','Net'],loc='center'); table.auto_set_font_size(False); table.set_fontsize(9); table.scale(1,1.3); buf=BytesIO(); d.png(fig,buf)
        return dict(time=time,summary=str(r['totals']),image=buf.getvalue())
    if view.startswith('Calibration'):
        rows,m=d.calibration(p,a.obs,a.obsout or None)
        checkpoint('Rendering calibration…')
        with tempfile.TemporaryDirectory() as tmp:
            d.export_calibration(p,rows,m,tmp,time,layer,a.site or None); data=(Path(tmp)/(view.split()[-1]+'.png')).read_bytes()
        return dict(time=time,summary=str(m['statistics']),image=data)
    if a.component.strip() and (kind!='concentration' or a.component.strip()!=p.component): raise ValueError('Unknown component or quantity')
    bt=float(a.base_time) if a.base_time.strip() else None; base=a.base or None
    only_layer=view=='Map'
    if a.other.strip():
        with d.Project(a.other) as q:
            if only_layer: v=d.compare_layer(p,q,kind,time,layer-1,base,a.base_b or None,bt,a.component or None)
            else: v=d.compare(p,q,kind,time,base,a.base_b or None,bt,a.component or None)
        title+=' | B − A'
    else:
        v=p.values_layer(kind,time,layer-1,base,bt) if only_layer else p.values(kind,time,base,bt)
    plane=v if only_layer else v[layer-1]
    text=str(d.stats(plane))+' | Saved TOTIM: '+', '.join(f'{x.totim:g}' for x in p.source(kind).time_axis.points[:30])
    if a.xy.strip():
        checkpoint('Locating point…'); i=p.grid.locate(*map(float,a.xy.split())); text+=f' | Cell2D {i+1}: {plane[i]}'
    diverging=bool(a.other.strip()) or kind=='drawdown'
    checkpoint('Preparing view…')
    if view=='3D':
        kw=dict(cmap='viridis',scalar_bar_args={'title':unit})
        if diverging:
            lim=float(d.np.max(d.np.abs(v.compressed()))) or 1.; kw.update(cmap='RdBu_r',clim=(-lim,lim))
        else:
            valid=v.compressed()
            if not len(valid): raise ValueError('No valid 3D cells')
            kw.update(clim=(float(valid.min()),float(valid.max())))
        mesh=d.mesh(p.grid,v,max_cells=a.lod_cells)
        text+=f" | LOD: {int(mesh.field_data['pv_displayed_cells'][0])}/{int(mesh.field_data['pv_source_cells'][0])} original cells (display only)"
        return dict(time=time,summary=text,mesh=mesh,kwargs=kw)
    fig=d.figure_section(p.grid,v,list(map(float,a.line.split())),title,unit,diverging) if view=='Section' else d.figure_map(p.grid,plane,title,unit,diverging)
    checkpoint('Rendering image…'); buf=BytesIO(); d.png(fig,buf)
    return dict(time=time,summary=text,image=buf.getvalue())
