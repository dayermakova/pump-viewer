"""CPU-only Qt budget panel and PNG/CSV export (no VTK or OpenGL)."""
from __future__ import annotations
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt, QRectF, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLabel,QPushButton,
    QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QFileDialog,QMessageBox,QSplitter)
from .font_resources import bundled_cyrillic_font
from pump_viewer.io.budget import BudgetProject
from pump_viewer.io.budget.export import (_unit, _num, selection, metadata, _write_meta,
                                         export_csv, source_kind, SOURCE_NOTE, format_discrepancy)

_LABELS={'STORAGE':'Storage','CONSTANT HEAD':'Constant head','DRAINS':'Drain','RECHARGE':'Recharge',
         'FLOW RIGHT FACE':'Right-face flow','FLOW FRONT FACE':'Front-face flow','FLOW LOWER FACE':'Lower-face flow'}


def _label(name): return _LABELS.get(name,name)

def font_family():
    path=bundled_cyrillic_font()
    if path:
        fid=QFontDatabase.addApplicationFont(path)
        families=QFontDatabase.applicationFontFamilies(fid)
        if families: return families[0]
    return 'DejaVu Sans'


def _heading(r,scope,number,kind,project):
    s={'domain':'Entire model','layer':f'Layer {(number or 0)+1}','zone':f'Zone {number}'}[scope]
    k={'rate':'Step flow rates','cumulative':'Cumulative since start','period':'Volume since period start'}[kind]
    source={'listing':'Listing','cbc':'CBC','unknown':'Source'}[source_kind(project,r)]
    return f'{s} · {k} · {_unit(project,kind)} | period {r.kper+1}, step {r.kstp+1}, TOTIM {_num(r.totim)} · {source}'


def _paint(p,rect,terms,totals,heading,view,family):
    p.fillRect(rect,QColor('white')); p.setPen(QColor('#172536')); p.setFont(QFont(family,11))
    x,y,w,h=rect.x(),rect.y(),rect.width(),rect.height()
    p.drawText(QRectF(x+12,y+5,w-24,48),Qt.TextWordWrap,heading)
    p.drawText(QRectF(x+12,y+h-42,w-24,36),Qt.TextWordWrap,
               f'Total: inflow {_num(totals[0])}   outflow {_num(totals[1])}   difference {_num(totals[2])}   discrepancy {format_discrepancy(totals[3])}')
    top=y+58; row=(h-104)/max(1,len(terms)+(1 if view=='table' else 0))
    if view=='table':
        cols=[.0,.47,.65,.82,1.0]
        for i,label in enumerate(('Term','Inflow','Outflow','Difference')):
            p.drawText(QRectF(x+12+(w-24)*cols[i],top,(w-24)*(cols[i+1]-cols[i]),row),Qt.AlignVCenter,label)
        for j,t in enumerate(terms,1):
            yy=top+j*row
            if j%2: p.fillRect(QRectF(x+8,yy,w-16,row),QColor('#eef2f5'))
            for i,v in enumerate((_label(t.name),_num(t.inflow),_num(t.outflow),_num(t.inflow-t.outflow))):
                p.drawText(QRectF(x+12+(w-24)*cols[i],yy,(w-24)*(cols[i+1]-cols[i]),row),Qt.AlignVCenter,str(v))
    else:
        labelw=min(270,w*.38); start=x+labelw; bw=max(1,w-labelw-95)
        maximum=max((max(t.inflow,t.outflow) for t in terms),default=0) or 1
        for i,t in enumerate(terms):
            yy=top+i*row
            p.setPen(QColor('#172536')); p.drawText(QRectF(x+10,yy,labelw-15,row),Qt.AlignVCenter.value|Qt.TextWordWrap.value,_label(t.name))
            for j,(val,color) in enumerate(((t.inflow,'#217b74'),(t.outflow,'#b66a37'))):
                by=yy+j*row*.45+2; width=bw*val/maximum
                p.fillRect(QRectF(start,by,width,max(1,row*.36)),QColor(color))
                p.drawText(QRectF(start+width+4,by,86,row*.43),Qt.AlignVCenter,_num(val))
        p.fillRect(QRectF(x+w-200,y+45,12,10),QColor('#217b74')); p.drawText(QRectF(x+w-184,y+39,72,20),Qt.AlignVCenter,'Inflow')
        p.fillRect(QRectF(x+w-100,y+45,12,10),QColor('#b66a37')); p.drawText(QRectF(x+w-84,y+39,72,20),Qt.AlignVCenter,'Outflow')


def export_png(project,key,path,scope='domain',number=None,kind='rate',view='chart'):
    r,terms,totals=selection(project,key,scope,number,kind)
    image=QImage(1300,max(480,120+58*len(terms)),QImage.Format_RGB32)
    painter=QPainter(image)
    try: _paint(painter,QRectF(image.rect()),terms,totals,_heading(r,scope,number,kind,project),view,font_family())
    finally: painter.end()
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    if not image.save(str(path),'PNG'): raise IOError(f'Could not write PNG {path}')
    _write_meta(path,metadata(project,r,terms,totals,scope,number,kind,view))


class BudgetChart(QWidget):
    def __init__(self):
        super().__init__(); self.data=None; self.setMinimumSize(420,250); self.family=font_family()
    def paintEvent(self,event):
        p=QPainter(self)
        try:
            if self.data: _paint(p,QRectF(self.rect()),*self.data,'chart',self.family)
            else: p.fillRect(self.rect(),QColor('white'))
        finally: p.end()


class BudgetPanel(QWidget):
    step_changed=Signal(object)
    def __init__(self):
        super().__init__(); self.project=None; self.head_keys={}; self.current_key=None
        layout=QVBoxLayout(self); controls=QHBoxLayout(); layout.addLayout(controls)
        self.step=QComboBox(); self.scope=QComboBox(); self.kind=QComboBox()
        for name,code in [('Flow rates','rate'),('Cumulative volumes','cumulative'),('Period volume to step','period')]: self.kind.addItem(name,code)
        for label,widget in [('Step',self.step),('Scope',self.scope),('Quantity',self.kind)]: controls.addWidget(QLabel(label)); controls.addWidget(widget)
        self.status=QLabel('No model open'); self.status.setWordWrap(True); layout.addWidget(self.status)
        split=QSplitter(Qt.Horizontal); layout.addWidget(split)
        self.table=QTableWidget(0,4); self.table.setHorizontalHeaderLabels(['Term','Inflow','Outflow','Difference']); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); split.addWidget(self.table)
        self.chart=BudgetChart(); split.addWidget(self.chart)
        buttons=QHBoxLayout(); layout.addLayout(buttons)
        for title,view in [('Chart PNG','chart'),('Table PNG','table'),('Table CSV','csv')]:
            b=QPushButton(title); b.clicked.connect(lambda checked=False,v=view:self._export(v)); buttons.addWidget(b)
        self.zones_button=QPushButton('Open zone map'); buttons.addWidget(self.zones_button); self.zones_button.clicked.connect(self._zones)
        self.step.currentIndexChanged.connect(self._step); self.scope.currentIndexChanged.connect(self.refresh); self.kind.currentIndexChanged.connect(self.refresh)
        self.dataset=None

    def bind(self,dataset,zones_path=None):
        self.dataset=dataset
        self.head_keys={(p.kstp,p.kper):i for i,p in enumerate(dataset.heads.time_axis.points)}
        try: self.set_project(BudgetProject.from_dataset(dataset,zones_path=zones_path))
        except Exception as exc: self.set_project(None); self.status.setText('Budget source error: '+str(exc))

    def set_project(self,project):
        old = getattr(self, 'project', None)
        if old is not None and old is not project and getattr(old.cbc, 'domain_only', False):
            old.cbc.close()
        self.project=project; self.current_key=None
        with QSignalBlocker(self.step),QSignalBlocker(self.scope):
            self.step.clear(); self.scope.clear(); self.scope.addItem('Entire model',('domain',None))
            if project:
                for key in project.keys: self.step.addItem(f'{key[1]+1}/{key[0]+1} · TOTIM {_num(project.totim(key))}',key)
                if project.cbc and not getattr(project.cbc, "domain_only", False):
                    for k in range(project.shape[0]): self.scope.addItem(f'Layer {k+1}',('layer',k))
                    if project.zones is not None:
                        for z in np.unique(project.zones):
                            if z>0:self.scope.addItem(f'Zone {z}',('zone',int(z)))
            self.current_key=self.step.currentData()
        self.refresh()

    def sync_head(self,key):
        self.current_key=key
        with QSignalBlocker(self.step):
            self.step.setCurrentIndex(next((i for i in range(self.step.count()) if self.step.itemData(i)==key),-1))
        self.refresh()

    def _step(self,*_):
        self.current_key=self.step.currentData(); self.refresh()
        if self.current_key is not None: self.step_changed.emit(self.current_key)

    def _zones(self):
        if self.dataset is None:return
        path,_=QFileDialog.getOpenFileName(self,'Zone map','','All files (*)')
        if path:self.bind(self.dataset,path)

    def refresh(self,*_):
        self.table.setRowCount(0); self.chart.data=None; self.chart.update()
        if self.project is None: self.status.setText('No budget data'); return
        p=self.project
        notes=[]
        if not p.cbc: notes.append('Layer and zone budgets unavailable: CBC unavailable')
        elif not getattr(p.cbc, 'domain_only', False) and (p.zones is None or not np.any(p.zones>0)): notes.append('Zone budget unavailable: no zone map')
        if p.zone_source: notes.append(p.zone_source)
        notes.extend(p.errors)
        if p.listing is not None and p.cbc is not None: notes.append(SOURCE_NOTE)
        try:
            if self.current_key is None: raise ValueError('No saved budget step')
            scope,num=self.scope.currentData(); kind=self.kind.currentData()
            r,terms,totals=selection(p,self.current_key,scope,num,kind)
            heading=_heading(r,scope,num,kind,p)
            if self.head_keys and self.current_key not in self.head_keys: notes.append('No heads for this step; map retains the last selected frame')
            self.status.setText(heading+' · '+Path(r.source).name+' | '+'; '.join(notes))
            rows=[(_label(t.name),t.inflow,t.outflow,t.inflow-t.outflow) for t in terms]+[('Total',*totals[:3]),('Discrepancy, %',None,None,totals[3])]
            self.table.setRowCount(len(rows))
            for i,row in enumerate(rows):
                for j,v in enumerate(row):
                    shown = format_discrepancy(v) if row[0]=='Discrepancy, %' and j==3 else (v if isinstance(v,str) else _num(v))
                    self.table.setItem(i,j,QTableWidgetItem(shown))
            self.chart.data=(terms,totals,heading); self.chart.setMinimumHeight(max(250,105+35*len(terms))); self.chart.update()
        except Exception as exc: self.status.setText(str(exc)+' | '+'; '.join(notes))

    def _export(self,view):
        if self.project is None:return
        path,_=QFileDialog.getSaveFileName(self,'Export budget','budget.'+('csv' if view=='csv' else 'png'))
        if not path:return
        try:
            scope,num=self.scope.currentData(); kind=self.kind.currentData()
            if view=='csv': export_csv(self.project,self.current_key,path,scope,num,kind)
            else: export_png(self.project,self.current_key,path,scope,num,kind,view)
        except Exception as exc: QMessageBox.warning(self,'Export budget',str(exc))
