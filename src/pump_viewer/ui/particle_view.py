"""Qt panel, persistent VTK overlays and CPU-only PNG export for J."""
from __future__ import annotations
from pathlib import Path
import json
import math
import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen, QPolygonF, QLinearGradient, QTextLayout, QTextOption
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QCheckBox,QComboBox,
                               QDoubleSpinBox,QPushButton,QFileDialog,QMessageBox)
from pump_viewer.analysis.particles import (calculate_scenarios,load_natural,STATUS)
from .font_resources import bundled_cyrillic_font
from .coordinator import Task
from pump_viewer.io.pmwin.porosity import DEFAULT_POROSITY

COLORS={('pumping','forward'):'#b91c1c',('pumping','backward'):'#083eaa',
        ('natural','forward'):'#a33c00',('natural','backward'):'#067349'}
SCENARIOS={'pumping':'Pumping','natural':'Natural scenario'}
DIRECTIONS={'forward':'forward','backward':'backward'}
ENDPOINTS={'drain':('#cf7800','Drain'), 'recharge':('#008b8b','Recharge'),
           'constant_head':('#13804b','Constant head'), 'barrier':('#8b36af','Barrier'),
           'other':('#343b46','Other endpoints')}
HEAD_PALETTE=('#440154','#3b528b','#21918c','#5ec962','#fde725')
TIME_UNITS_RU={'days':'days','day':'days','d':'days','seconds':'s','minutes':'min',
               'hours':'h','years':'year'}

def endpoint_group(status): return status if status in ENDPOINTS else 'other'


def legend(result,direction): return f'{SCENARIOS[result.metadata["scenario"]]}: {DIRECTIONS[direction]}'


def _wrapped_legend_layout(text, font, width):
    """Measure and wrap provenance even when it contains a long file path."""
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    height = 0.0
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        line.setPosition(QPointF(0., height))
        height += line.height()
    layout.endLayout()
    return layout


def export_particles(path,dataset,results,layer,*,size=(1920,1080),background_mode='head',
                     background_values=None,background_valid=None):
    """Standalone CPU map PNG with a head or drawdown background and pathlines."""
    if not results or not any(r.paths for r in results): raise ValueError('No calculated pathlines')
    if not any(len(p.points)>1 for r in results for p in r.paths):
        raise ValueError('All seeds stopped without movement; no pathline PNG created')
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    requested_w,h=map(int,size); margin=90; legend_width=365; gap=35
    g=dataset.grid; sx=float(g.delr.sum()); sy=float(g.delc.sum())
    map_width=requested_w-2*margin-legend_width-gap
    scale=min(map_width/sx,(h-200)/sy)
    if scale<=0: raise ValueError('PNG dimensions too small')
    x0=margin; y0=135; rw=sx*scale; rh=sy*scale
    lx=x0+rw+gap
    # Crop unused right-hand canvas while retaining a consistent legend margin.
    canvas_w=min(requested_w,max(int(math.ceil(lx+legend_width+margin)),int(math.ceil(x0+rw+margin))))
    if canvas_w<lx+250: raise ValueError('PNG too narrow for legend')
    image=QImage(canvas_w,h,QImage.Format_RGB32); image.fill(QColor('#ffffff'))
    painter=QPainter(image); painter.setRenderHint(QPainter.Antialiasing)
    fontpath=bundled_cyrillic_font(); family='DejaVu Sans'
    if fontpath:
        ident=QFontDatabase.addApplicationFont(fontpath)
        families=QFontDatabase.applicationFontFamilies(ident)
        if families: family=families[0]
    def text(x,y,s,pt=17,color='#172536'):
        painter.setFont(QFont(family,pt)); painter.setPen(QColor(color)); painter.drawText(QPointF(x,y),s)
    def head_color(t):
        t=max(0.,min(1.,float(t))); x=t*(len(HEAD_PALETTE)-1); j=min(int(x),len(HEAD_PALETTE)-2)
        a,b=QColor(HEAD_PALETTE[j]),QColor(HEAD_PALETTE[j+1]); f=x-j
        return QColor(*(round(u+(v-u)*f) for u,v in zip(a.getRgb()[:3],b.getRgb()[:3])))
    def pixel(x,y): return QPointF(x0+x*scale,y0+(sy-y)*scale)
    result=results[0]
    if background_mode not in ('head','drawdown'):
        raise ValueError('Particle background must be head or drawdown')
    if background_values is None:
        if background_mode != 'head':
            raise ValueError('Drawdown background values were not supplied')
        values=np.asarray(np.ma.getdata(result.heads[layer])); mask=np.array(result.valid[layer],dtype=bool,copy=True)
    else:
        values=np.asarray(np.ma.getdata(background_values)[layer],dtype=float)
        mask=np.array(background_valid[layer],dtype=bool,copy=True) if background_valid is not None else np.isfinite(values).copy()
    mask &= np.isfinite(values)
    good=values[mask]; low=float(good.min()) if good.size else 0.; high=float(good.max()) if good.size else 0.
    xe=np.r_[0.,np.cumsum(g.delr)]; ye=np.r_[0.,np.cumsum(g.delc)]
    painter.setRenderHint(QPainter.Antialiasing,False); painter.setPen(Qt.NoPen)
    tr=dataset.transform
    for i in range(g.nrow):
        for j in range(g.ncol):
            xx=xe[j] if tr.col_zero_west else sx-xe[j+1]
            yy=sy-ye[i] if tr.row_zero_north else ye[i+1]
            if mask[i,j]:
                t=(float(values[i,j])-low)/(high-low) if high>low else .5
                c=head_color(t)
            else: c=QColor('#d9dde2')
            painter.fillRect(QRectF(x0+xx*scale,y0+(sy-yy)*scale,g.delr[j]*scale+.4,g.delc[i]*scale+.4),c)
    painter.setRenderHint(QPainter.Antialiasing,True)
    painter.setPen(QPen(QColor('#576677'),1)); painter.drawRect(QRectF(x0,y0,rw,rh))
    for res in results:
        for p in res.paths:
            color=QColor(COLORS[res.metadata['scenario'],p.direction]); painter.setPen(QPen(color,1.6))
            pts=[pixel(x,y) for x,y,z in p.points]
            if len(pts)>1:
                painter.drawPolyline(QPolygonF(pts))
                # The arrow follows integration direction; backward means
                # integration against the physical flow field.
                end=pts[-1]
                for prev in reversed(pts[:-1]):
                    dx=end.x()-prev.x(); dy=end.y()-prev.y(); d=math.hypot(dx,dy)
                    if d>4:
                        ux,uy=dx/d,dy/d
                        painter.drawLine(end,QPointF(end.x()-6*ux+3*uy,end.y()-6*uy-3*ux))
                        painter.drawLine(end,QPointF(end.x()-6*ux-3*uy,end.y()-6*uy+3*ux)); break
            painter.setBrush(color); painter.drawEllipse(pts[0],2.5,2.5)
            endpoint=QColor(ENDPOINTS[endpoint_group(p.status)][0]); painter.setPen(QPen(QColor('#ffffff'),.8)); painter.setBrush(endpoint); painter.drawEllipse(pts[-1],3.4,3.4); painter.setBrush(Qt.NoBrush)
    text(margin,45,'Instantaneous pathlines • '+dataset.metadata.name,26)
    unit=TIME_UNITS_RU.get(str(dataset.metadata.time_unit.value),str(dataset.metadata.time_unit.value))
    text(margin,83,'; '.join(f'{SCENARIOS[r.metadata["scenario"]]}: TOTIM {r.metadata["totim"]:g} {unit}' for r in results),17)
    ly=y0+25
    text(lx,ly,'Pathlines',20); ly+=30
    for res in results:
        for d in dict.fromkeys(p.direction for p in res.paths):
            c=COLORS[res.metadata['scenario'],d]; painter.setPen(QPen(QColor(c),4)); painter.drawLine(QPointF(lx,ly-5),QPointF(lx+25,ly-5))
            text(lx+32,ly,legend(res,d),12); ly+=24
        text(lx,ly,f'Seeds: {res.metadata["seed_count"]}; paths: {len(res.paths)}',13); ly+=25
        for status,n in res.metadata['status_counts'].items():
            text(lx,ly,f'{STATUS.get(status,status)}: {n}',11); ly+=19
        ly+=10
    text(lx,ly,'Dot — seed; arrow — integration direction',11); ly+=20
    text(lx,ly,'End: orange — drain; green — constant head',10); ly+=17
    text(lx,ly,'Teal — recharge; purple — barrier; gray — other',10); ly+=25
    background_label = 'Head' if background_mode == 'head' else 'Drawdown (Δh)'
    text(lx,ly,f'{background_label}, m • layer L{layer+1}',13); ly+=17
    bar=QRectF(lx,ly,220,12); gradient=QLinearGradient(bar.topLeft(),bar.topRight())
    for i,color in enumerate(HEAD_PALETTE): gradient.setColorAt(i/(len(HEAD_PALETTE)-1),QColor(color))
    painter.fillRect(bar,gradient); painter.setPen(QPen(QColor('#596579'),.7)); painter.drawRect(bar); ly+=29
    if good.size:
        text(lx,ly,f'{low:.2f} m',10); text(lx+160,ly,f'{high:.2f} m',10)
    else:
        text(lx,ly,'No valid values',10)
    ly+=19
    text(lx,ly,'Gray — missing / inactive',10); ly+=25
    porosity = result.metadata.get('porosity')
    porosity_label = 'spatial field' if porosity == 'spatial' else f'{porosity:g}' if isinstance(porosity,(int,float)) else 'not available'
    # A separate, width-constrained provenance line prevents clipping on the
    # right, while the JSON keeps the exact full origin unchanged.
    text(lx,ly,f'Effective porosity: {porosity_label}',11)
    origin = result.metadata.get('porosity_origin')
    if origin:
        painter.setFont(QFont(family,11))
        painter.setPen(QColor('#172536'))
        wrapped = _wrapped_legend_layout(str(origin), painter.font(),
                                         min(legend_width, canvas_w-lx-12))
        wrapped.draw(painter,QPointF(lx,ly+4))
    text(margin,h-35,'Local model coordinates • instantaneous pathlines • no vertical exaggeration',13)
    painter.end()
    if not image.save(str(path),'PNG'): raise OSError(f'Could not save {path}')
    meta=dict(view='particles',background_layer=layer+1,background=background_mode,background_units='m',
              background_range=[low,high] if good.size else None,background_palette=list(HEAD_PALETTE),
              projection='model_xy',results=[r.metadata for r in results])
    if len(results)==1: meta.update(results[0].metadata)
    Path(str(path)+'.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    return path


def _display_xyz(points,dataset,block,ve):
    xyz=np.array(points,copy=True); tr=dataset.transform; low=float(dataset.grid.botm.min())
    angle=math.radians(tr.rotation_deg); x,y=xyz[:,0].copy(),xyz[:,1].copy()
    xyz[:,0]=tr.x_origin+x*math.cos(angle)-y*math.sin(angle)
    xyz[:,1]=tr.y_origin+x*math.sin(angle)+y*math.cos(angle)
    xyz[:,2]=low+(xyz[:,2]-low)*ve if block else max(float(dataset.grid.delr.sum()),float(dataset.grid.delc.sum()))*1e-4
    return xyz


def overlay_mesh(result,direction,dataset,*,block=False,ve=1.):
    import pyvista as pv
    points=[]; lines=[]; start=0
    for p in result.paths:
        if p.direction!=direction or len(p.points)<2: continue
        xyz=_display_xyz(p.points,dataset,block,ve)
        n=len(xyz); points.append(xyz); line=np.empty(n+1,dtype=np.int64); line[0]=n; line[1:]=np.arange(start,start+n); lines.append(line); start+=n
    if not points: return None
    mesh=pv.PolyData(np.concatenate(points), lines=np.concatenate(lines))   # lines only (no vertex cells)
    return mesh


def endpoint_mesh(results,group,dataset,*,block=False,ve=1.):
    import pyvista as pv
    points=[p.points[-1] for r in results for p in r.paths if endpoint_group(p.status)==group]
    if not points:return None
    return pv.PolyData(_display_xyz(np.array(points),dataset,block,ve))


class ParticlePanel(QWidget):
    def __init__(self,window):
        super().__init__(); self.window=window; self.dataset=None; self.natural=None
        self.results=(); self.click=None; self._active=None; self._desired=None; self._closed=False
        layout=QVBoxLayout(self); controls=QHBoxLayout(); layout.addLayout(controls)
        self.enabled=QCheckBox('Show pathlines'); controls.addWidget(self.enabled)
        self.direction=QComboBox(); self.seed=QComboBox(); self.scenario=QComboBox(); self.layers=QComboBox()
        for widget,items in ((self.direction,[('Backward','backward'),('Forward','forward'),('Both directions','both')]),
            (self.seed,[('Drains','drains'),('Coarse grid','grid'),('Map click','click')]),
            (self.scenario,[('Pumping','pumping'),('Natural','natural'),('Both scenarios','both')]),
            (self.layers,[('Selected layer','current'),('All layers','all')])):
            for name,val in items: widget.addItem(name,val)
            controls.addWidget(widget); widget.currentIndexChanged.connect(self.refresh)
        self.scenario.model().item(1).setEnabled(False); self.scenario.model().item(2).setEnabled(False)
        self.porosity=QDoubleSpinBox(); self.porosity.setRange(.0001,1.); self.porosity.setDecimals(4); self.porosity.setSingleStep(.05); self.porosity.setValue(DEFAULT_POROSITY)
        controls.addWidget(QLabel('Effective porosity')); controls.addWidget(self.porosity)
        self.porosity_source=QComboBox(); self.porosity_source.setObjectName('porosity_source')
        self.porosity_source.addItem('Project porosity','project')
        self.porosity_source.addItem('User override','user')
        self.porosity_source.addItem('Assumed default 0.25','default')
        self.porosity_source.setToolTip('Priority: User override > verified project porosity > assumed default 0.25')
        controls.addWidget(QLabel('Source')); controls.addWidget(self.porosity_source)
        self.porosity_note=QLabel('Assumed effective porosity: 0.25'); self.porosity_note.setWordWrap(True); layout.addWidget(self.porosity_note)
        self.porosity.valueChanged.connect(self._porosity_changed)
        self.porosity_source.currentIndexChanged.connect(self._porosity_changed)
        self.translucent=QCheckBox('Translucent 3D block when showing pathlines'); self.translucent.setChecked(True); layout.addWidget(self.translucent); self.translucent.toggled.connect(self.draw)
        self.open_natural=QPushButton('Natural project…'); layout.addWidget(self.open_natural); self.open_natural.clicked.connect(self._open_natural)
        self.export_button=QPushButton('Particle PNG'); layout.addWidget(self.export_button); self.export_button.clicked.connect(self._export)
        self.export_button.setEnabled(False); self.legend_label=QLabel(); self.legend_label.setWordWrap(True); layout.addWidget(self.legend_label)
        self.status=QLabel('No model open'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.enabled.toggled.connect(self.refresh)

    def bind(self,dataset):
        self.dataset=dataset
        field=dataset.metadata.effective_porosity
        with QSignalBlocker(self.porosity), QSignalBlocker(self.porosity_source):
            self.porosity_source.model().item(0).setEnabled(field is not None)
            self.porosity_source.setItemData(0, dataset.metadata.porosity_source or 'No project porosity', Qt.ToolTipRole)
            self.porosity_source.setCurrentIndex(0 if field is not None else 2)
            self.porosity.setValue(DEFAULT_POROSITY)
        self._porosity_changed()

    def porosity_choice(self):
        """(values, origin, label) used for pore velocity; the source array is never modified."""
        from pump_viewer.io.pmwin.porosity import effective_porosity
        mode=self.porosity_source.currentData(); md=self.dataset.metadata; ib=self.dataset.boundaries.ibound
        if mode=='user':
            return effective_porosity(None, ib, override=self.porosity.value())
        if mode=='project' and md.effective_porosity is not None:
            return effective_porosity(md.effective_porosity, ib, field_source=md.porosity_source)
        return effective_porosity(None, ib)

    def _porosity_changed(self,*_):
        mode=self.porosity_source.currentData()
        self.porosity.setEnabled(mode=='user')
        if self.dataset is not None:
            _v,_o,label=self.porosity_choice()
            note=self.dataset.metadata.porosity_source
            self.porosity_note.setText('Porosity for velocity — '+label
                                       +(f'\nProject file: {note}' if note and mode!='project' else ''))
        self.refresh()

    def _project(self): return self.window.budget_panel.project

    def _open_natural(self):
        if self.dataset is None: return
        path=QFileDialog.getExistingDirectory(self,'Natural project folder with independent heads and CBC')
        if not path: return
        if self._active is not None:
            self.status.setText('Current calculation is still running'); return
        try: new=load_natural(self.dataset,path)
        except Exception as exc: QMessageBox.warning(self,'Natural scenario',str(exc)); return
        if self.natural: self.natural[0].close()
        self.natural=new
        self.scenario.model().item(1).setEnabled(True); self.scenario.model().item(2).setEnabled(bool(self._project() and self._project().cbc))
        self.scenario.setCurrentIndex(1); self.refresh()

    def clear(self):
        had_results=bool(self.results); self.results=(); self.export_button.setEnabled(False); self.legend_label.clear()
        if had_results and not getattr(self,'_suspended',False):   # animation keeps its own block opacity
            for actor in self.window.block_actors: actor.prop.opacity=1.
        for plot in (self.window.map_plot,self.window.block_plot):
            changed=False
            for name in list(plot.actors):
                if name.startswith('particles_'):
                    plot.remove_actor(name,reset_camera=False,render=False); changed=True
            if changed or (had_results and plot is self.window.block_plot): plot.render()

    def refresh(self,*_):
        if self._closed or self.dataset is None: return
        project=self._project(); available=bool(project and project.cbc)
        self.scenario.model().item(0).setEnabled(available)
        if not available and self.natural and self.scenario.currentData()!='natural':
            self.scenario.setCurrentIndex(1); return
        if not available and self.natural is None:
            self.status.setText('No CBC flow data. Heads cannot replace flows.'); self.clear(); self._desired=None; return
        if not self.enabled.isChecked():
            self.status.setText('Instantaneous pathlines at selected time (hidden)'); self.clear(); self._desired=None; return
        b=self.window.bundle
        if b is None or b.time_index!=self.window.state.requested_time_index:
            self.clear(); self._desired=None; self.status.setText('Waiting for selected frame'); return
        rule=self.seed.currentData(); layer=self.window.state.primary_layer
        if rule=='click' and (self.click is None or (self.layers.currentData()=='current' and self.click[0]!=layer)):
            self.clear(); self._desired=None; self.status.setText('Select a cell on the map'); return
        layers=tuple(range(self.dataset.grid.nlay)) if self.layers.currentData()=='all' else (layer,)
        use_project=(self.porosity_source.currentData(), self.porosity.value())
        values,origin,plabel=self.porosity_choice()
        options=dict(layers=layers,direction=self.direction.currentData(),seed_rule=rule,click=self.click)
        scenario=self.scenario.currentData()
        token=(id(project),id(self.natural),b.time_index,scenario,tuple(options.items()),use_project)
        if token==self._desired: return
        self._desired=token; self.clear(); self.status.setText('Calculating instantaneous pathlines…')
        natural=self.natural
        def operation():
            opts=dict(options, porosity=values, porosity_origin=origin, porosity_label=plabel)
            results=calculate_scenarios(self.dataset,project,b.time_index,natural=natural,scenario=scenario,heads=b.heads,**opts)
            for result in results:
                result.metadata['porosity_origin']=plabel
            return results
        self._operation=operation
        self._dispatch()

    def _dispatch(self):
        if self._active is not None or self._desired is None or self._closed: return
        task=Task(self._desired,self._operation); self._active=task
        task.signals.ready.connect(self._ready); task.signals.error.connect(self._error)
        self.window.coordinator.pool.start(task)

    def _ready(self,payload):
        token,results=payload; self._active=None
        if self._closed:return
        if token==self._desired:
            self.results=results
            try: self.draw()
            except Exception as exc:
                self.clear(); self.status.setText('Pathline display error: '+str(exc)); return
            self.export_button.setEnabled(any(len(p.points)>1 for r in results for p in r.paths))
            labels=[]; legend_items=[]
            for r in results:
                legend_items.extend(f'<span style="color:{COLORS[r.metadata["scenario"],d]}">━━ {legend(r,d)}</span>' for d in dict.fromkeys(p.direction for p in r.paths))
                labels.append(f'TOTIM {r.metadata["totim"]:g}; '+', '.join(f'{STATUS[k]}: {v}' for k,v in r.metadata['status_counts'].items()))
                if r.metadata.get('porosity_label'):
                    labels.append('Porosity: '+r.metadata['porosity_label'])
                if r.metadata['porosity'] is not None:
                    times=[v for v in r.metadata['travel_time_estimates'] if v is not None]
                    if times: labels.append(f'Estimated travel time along traced portion (porosity dependent): {min(times):.3g}–{max(times):.3g} {r.metadata["time_unit"]}')
            end_items=[f'<span style="color:{color}">● {label}</span>' for color,label in ENDPOINTS.values()]
            self.legend_label.setText(' &nbsp; '.join(legend_items)+'<br>Endpoints: '+' &nbsp; '.join(end_items))
            self.status.setText('Instantaneous pathlines; cell-center seeds; map projects all paths.\n'+'\n'.join(labels))
        else: self._dispatch()

    def _error(self,token,message):
        self._active=None
        if self._closed:return
        if token==self._desired:self.status.setText('Particles: '+message)
        else:self._dispatch()

    def suspend_overlay(self,flag):
        """Stage 7: while particles animate, the controller shows its own dim frozen reference lines."""
        self._suspended=bool(flag)
        for plot in (self.window.map_plot,self.window.block_plot):
            for name,actor in list(plot.actors.items()):
                if name.startswith('particles_'): actor.SetVisibility(not self._suspended)

    def draw(self,*_):
        if not self.results:return
        if not getattr(self,'_suspended',False):
            for actor in self.window.block_actors: actor.prop.opacity=.25 if self.translucent.isChecked() else 1.
        for res in self.results:
            for d in dict.fromkeys(p.direction for p in res.paths):
                key=(res.metadata['scenario'],d); name='particles_'+'_'.join(key)
                for plot,block in ((self.window.map_plot,False),(self.window.block_plot,True)):
                    mesh=overlay_mesh(res,d,self.dataset,block=block,ve=self.window.state.ve)
                    if mesh is not None: plot.add_mesh(mesh,color=COLORS[key],name=name,line_width=2.5,pickable=False,reset_camera=False,render=False)
        for plot,block in ((self.window.map_plot,False),(self.window.block_plot,True)):
            for group,(color,_) in ENDPOINTS.items():
                mesh=endpoint_mesh(self.results,group,self.dataset,block=block,ve=self.window.state.ve)
                if mesh is not None: plot.add_mesh(mesh,color=color,name='particles_end_'+group,point_size=6,
                    render_points_as_spheres=True,pickable=False,reset_camera=False,render=False)
        if getattr(self,'_suspended',False): self.suspend_overlay(True)
        self.window.map_plot.render(); self.window.block_plot.render()

    def pick(self,cell):
        if self.enabled.isChecked() and self.seed.currentData()=='click': self.click=cell; self.refresh()

    def _export(self):
        name,_=QFileDialog.getSaveFileName(self,'Export particles','particles.png','PNG (*.png)')
        if name:
            try: export_particles(name,self.dataset,self.results,self.window.state.primary_layer)
            except Exception as exc: QMessageBox.warning(self,'Export particles',str(exc))

    def close_sources(self):
        self._closed=True; self._desired=None
        if self.natural: self.natural[0].close()
