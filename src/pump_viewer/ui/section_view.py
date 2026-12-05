"""CPU-painted cell section. Screen and PNG share the same drawing code."""
from __future__ import annotations
import json
import math
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen
from PySide6.QtWidgets import (QWidget, QLabel, QComboBox, QSpinBox, QPushButton,
                               QCheckBox, QHBoxLayout, QVBoxLayout)
from pump_viewer.analysis.section import SectionLine, SectionService
from pump_viewer.analysis.section_quality import profile_statistics
from .font_resources import bundled_cyrillic_font


def section_font():
    path = bundled_cyrillic_font()
    if path:
        ident = QFontDatabase.addApplicationFont(path)
        if ident >= 0:
            families = QFontDatabase.applicationFontFamilies(ident)
            if families:
                return families[0]
    return 'DejaVu Sans'


def fixed_section_range(mode, head_ranges, drawdown_ranges, manual=None):
    """All-layer section always uses a fixed all-layer range, or manual limits."""
    if mode == 'drawdown':
        return manual if manual is not None else (drawdown_ranges.global_range if drawdown_ranges is not None else None)
    ranges = [r for r in (head_ranges or ()) if r is not None]
    return (min(r[0] for r in ranges), max(r[1] for r in ranges)) if ranges else None


def _color(value, limits):
    # Same sequential palette family as the map; no normalization of physical data.
    colors = ('#440154', '#3b528b', '#21918c', '#5ec962', '#fde725')
    lo, hi = limits
    t = .5 if lo == hi else max(0., min(1., (float(value)-lo)/(hi-lo)))
    x = t*(len(colors)-1)
    j = min(int(x), len(colors)-2)
    a, b = QColor(colors[j]), QColor(colors[j+1])
    f = x-j
    return QColor(*(round(u+(v-u)*f) for u,v in zip(a.getRgb()[:3], b.getRgb()[:3])))


class SectionCanvas(QWidget):
    picked = Signal(int, int, int, float)

    def __init__(self, parent=None, font_family=None):
        super().__init__(parent)
        self.font_family = font_family or section_font()
        self.setMinimumSize(400, 240)       # RC-02: axis + legend need 115 px, data >= 60 px
        self.profile = None
        self.mode = 'head'
        self.limits = None
        self.ve = 1.
        self.step = 1.
        self.fill = True
        self.cell_grid = False
        self.show_features = True
        self.scale_policy = None
        self.scale_details = {}
        self.contours = False
        self.ready = False
        self.message = 'Open a model'
        self.model_name = ''
        self.quantity_label = None        # e.g. 'Compaction, mm' in a result window (V1 stage 5)
        self.time_unit = ''
        self.scale_scope = ''
        self._projection = None

    def set_data(self, profile, *, mode='head', limits=None, ve=1., step=1., ready=True,
                 message='', model_name='', time_unit='', scale_scope=''):
        self.profile, self.mode, self.limits = profile, mode, limits
        self.ve, self.step = float(ve), float(step)
        self.ready = bool(ready and profile is not None)
        self.message, self.model_name, self.time_unit = message, model_name, time_unit
        self.scale_scope = scale_scope
        self._projection = None
        self.update()

    def _font(self, painter, pixels, bold=False):
        font = QFont(self.font_family)
        font.setPixelSize(pixels)
        font.setBold(bold)
        painter.setFont(font)

    def _stretch_note(self, w=None, h=None):
        """Marked horizontal stretch (VIS-04): same geometry rule as _draw."""
        if not getattr(self, 'fill_panel', False) or self.profile is None or w is None:
            return ''
        g = self.profile.geometry
        left, right, upper, lower = 90., w-154., (76. if g.warnings else 58.), h-115.
        s0, s1 = float(g.edges[0]), float(g.edges[-1])
        z0, z1 = float(g.bottom.min()), float(g.top.max())
        if lower - upper < 30 or s1 <= s0 or z1 <= z0:
            return ''
        unit = min((right-left)/(s1-s0), (lower-upper)/((z1-z0)*self.ve))
        sx = (right-left)/(s1-s0)
        if sx <= unit*1.02:
            return ''
        return f' | stretched to panel width: displayed VE ×{unit*self.ve/sx:.1f}'

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            self._projection = self.draw(painter, self.width(), self.height())
        finally:
            painter.end()

    def draw(self, p, width, height):
        # Logical 960x>=320 canvas, preserving physical aspect (including VE).
        minimum_height = max(320., 210.+18.*self.profile.geometry.top.shape[0]) if self.profile is not None else 320.
        factor = min(width/960., height/minimum_height)
        # VIS-04: a wide, shallow panel uses its full width (logical canvas widened, not scaled up)
        logical_w = 960. if not getattr(self, 'fill_panel', False) else max(960., width/factor)
        offset = (width-logical_w*factor)/2
        h = height/factor
        p.save()
        try:
            p.fillRect(QRectF(0,0,width,height),QColor('white'))
            p.translate(offset,0)
            p.scale(factor, factor)
            projection = self._draw(p, logical_w, h)
            return None if projection is None else (*projection, factor, offset)
        finally:
            p.restore()

    def _draw(self, p, w, h):
        p.fillRect(QRectF(0,0,w,h), QColor('white'))
        p.setPen(QColor('#172535'))
        self._font(p, 19, True)
        p.drawText(QPointF(16,24), f'{self.model_name} | Vertical section' if self.model_name else 'Vertical section')
        self._font(p, 13)
        profile = self.profile
        if profile is None:
            p.drawText(QPointF(16,52), self.message or 'No head data')
            return None
        g = profile.geometry
        data_name = 'Head' if self.mode == 'head' else 'Δh'
        qlabel = self.quantity_label or f'{data_name}, m'
        p.drawText(QPointF(16,45), f'{g.line.description()} | ' + ('static parameter' if getattr(self, 'static', False) else f'TOTIM {profile.totim:g} {self.time_unit}') + f' | {qlabel} | VE ×{self.ve:g}' + self._stretch_note(w, h))
        notes = '; '.join(g.warnings)
        if notes:
            p.drawText(QPointF(16,63), notes)
        left, right, upper, lower = 90., w-154., (76. if notes else 58.), h-115.
        if lower-upper < 30:
            return None
        s0, s1 = float(g.edges[0]), float(g.edges[-1])
        z0, z1 = float(g.bottom.min()), float(g.top.max())
        unit = min((right-left)/(s1-s0), (lower-upper)/((z1-z0)*self.ve))
        sx, sy = unit, unit*self.ve
        self.display_ve = self.ve
        if getattr(self, 'fill_panel', False) and (right-left)/(s1-s0) > sx*1.02:
            sx = (right-left)/(s1-s0)          # stretched horizontally to fill the panel -- marked below
            self.display_ve = sy/sx
        x0 = left + ((right-left)-(s1-s0)*sx)/2
        y0 = upper
        x = lambda s: x0+(float(s)-s0)*sx
        y = lambda z: y0+(z1-float(z))*sy
        values = profile.heads if self.mode == 'head' else profile.drawdown
        valid = profile.valid if self.mode == 'head' else profile.drawdown_valid
        can_color = self.ready and self.limits is not None and values is not None
        ink = QColor('#253449')
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for k in range(g.top.shape[0]):
            for n in range(len(g.rows)):
                rect = QRectF(x(g.edges[n]), y(g.top[k,n]),
                              x(g.edges[n+1])-x(g.edges[n]), y(g.bottom[k,n])-y(g.top[k,n]))
                if profile.inactive[k,n]:
                    color = QColor('#aeb7c2')
                elif profile.dry[k,n]:
                    color = QColor('#e6c8a4')
                elif getattr(profile, 'zero', None) is not None and profile.zero[k,n]:
                    color = QColor('#3f3f46')        # porosity exactly 0 (POR-02)
                elif profile.suspect[k,n] or (self.mode == 'drawdown' and profile.baseline_suspect is not None and profile.baseline_suspect[k,n]):
                    color = QColor('#d9a1b4')
                elif not profile.valid[k,n] or (valid is not None and not valid[k,n]):
                    color = QColor('#d9dde2')
                elif can_color and self.fill:
                    color = _color(values[k,n], self.limits)
                else:
                    color = QColor('#f5f7f9')
                p.fillRect(rect, color)
                const = getattr(profile, 'constant', None)
                if const is not None and const[k,n]:
                    # VIS-11: constant concentration outlined; the fill keeps the concentration colour
                    p.save(); p.setPen(QPen(QColor('#b91c1c'), 2.0)); p.drawRect(rect.adjusted(1,1,-1,-1)); p.restore()
                if self.cell_grid:
                    p.setPen(QPen(QColor('#81909d'), .35))
                    p.drawRect(rect)
        # Draw only actual stepped geological contacts, over all fills. No
        # vertical cell-edge strokes unless explicitly enabled.
        p.setPen(QPen(ink, .8))
        for boundary in [*g.top, g.bottom[-1]]:
            for n, z in enumerate(boundary):
                p.drawLine(QPointF(x(g.edges[n]),y(z)),QPointF(x(g.edges[n+1]),y(z)))
                if n+1 < len(boundary) and boundary[n+1] != z:
                    p.drawLine(QPointF(x(g.edges[n+1]),y(z)),QPointF(x(g.edges[n+1]),y(boundary[n+1])))
        # Discrete contours: threshold crossings at shared faces, no interpolated values.
        if can_color and self.contours and self.step > 0:
            self._draw_contours(p,g,values,valid,x,y)
        if self.show_features:
            for marker in profile.markers:
                xx = x(marker['distance'])
                if marker['kind']=='HFB':
                    p.setPen(QPen(QColor('white'),4))
                    p.drawLine(QPointF(xx,y(marker['top'])),QPointF(xx,y(marker['bottom'])))
                    p.setPen(QPen(QColor('#be185d'),2,Qt.DashLine))
                    p.drawLine(QPointF(xx,y(marker['top'])),QPointF(xx,y(marker['bottom'])))
                else:
                    yy = y(marker['display_elevation'])
                    p.setPen(QPen(QColor('white'),3))
                    p.drawLine(QPointF(xx-4,yy),QPointF(xx+4,yy))
                    p.setPen(QPen(QColor('#006b75'),1.5))
                    p.drawLine(QPointF(xx-4,yy),QPointF(xx+4,yy))
                    p.drawLine(QPointF(xx,yy-3),QPointF(xx,yy+3))
        p.setPen(QPen(ink, 1.))
        self._font(p, 12)
        p.drawLine(QPointF(x(s0),y(z0)+5), QPointF(x(s1),y(z0)+5))
        for s in np.linspace(s0,s1,max(2,min(5,int((x(s1)-x(s0))/75)+1))):
            xx = x(s)
            p.drawLine(QPointF(xx,y(z0)+5),QPointF(xx,y(z0)+10))
            p.drawText(QRectF(xx-44,y(z0)+12,88,16), int(Qt.AlignHCenter), f'{s:.5g}')
        p.drawText(QRectF(left, y(z0)+30, right-left, 18),int(Qt.AlignHCenter),'Distance along line, m')
        axis_x = x(s0)-5
        p.drawLine(QPointF(axis_x,y(z0)),QPointF(axis_x,y(z1)))
        for z in np.linspace(z0,z1,5):
            yy = y(z)
            p.drawLine(QPointF(axis_x-4,yy),QPointF(axis_x,yy))
            p.drawText(QRectF(axis_x-67,yy-8,61,16),int(Qt.AlignRight),f'{z:.5g}')
        p.save()
        p.translate(16,(y(z0)+y(z1))/2)
        p.rotate(-90)
        p.drawText(QRectF(-120,-8,240,16),int(Qt.AlignHCenter),'Elevation, m')
        p.restore()
        # Layer labels with leaders; thin layers remain distinguishable by label.
        centers = [(y(g.top[k,-1])+y(g.bottom[k,-1]))/2 for k in range(g.top.shape[0])]
        # Spread labels by measured font height, including very thin layers.
        label_step = p.fontMetrics().height()+7
        label_top = y(z1)+2
        label_bottom = max(y(z0)-2, label_top + label_step*(len(centers)-1))
        positions = []
        for center in centers:
            positions.append(max(center, positions[-1]+label_step if positions else label_top))
        if positions[-1] > label_bottom:
            positions[-1] = label_bottom
            for k in range(len(positions)-2,-1,-1):
                positions[k] = min(positions[k],positions[k+1]-label_step)
        for k, (cy, ly) in enumerate(zip(centers,positions)):
            p.setPen(QPen(ink,.65))
            p.drawLine(QPointF(x(s1),cy),QPointF(x(s1)+12,ly))
            p.drawText(QPointF(x(s1)+16,ly+4),f'Layer {k+1}')
        p.setPen(ink)
        # Keep axes and legend adjacent to actual plot, not the canvas edge.
        yy = max(y(z0)+62, positions[-1]+20)
        xx, span = 90., 220.
        if can_color:
            for j in range(100):
                val = self.limits[0]+(self.limits[1]-self.limits[0])*j/99
                p.fillRect(QRectF(xx+span*j/100,yy,span/100+.5,10),_color(val,self.limits))
            p.drawText(QPointF(xx,yy-4),f'{self.limits[0]:.6g}')
            p.drawText(QRectF(xx,yy-17,span,14),int(Qt.AlignRight),f'{self.limits[1]:.6g}')
            count_low = int(np.count_nonzero(valid & (values < self.limits[0])))
            count_high = int(np.count_nonzero(valid & (values > self.limits[1])))
            p.drawText(QPointF(xx,yy+25), f'{qlabel} | {self.scale_scope}')
            if count_low or count_high:
                p.drawText(QPointF(xx,yy+41),f'Outside scale: below — {count_low} cells; above — {count_high} cells (color clipped)')
        else:
            p.drawText(QPointF(xx,yy+10),self.message or 'No valid values for scale')
        legend = [(340,'#e6c8a4','Dry'),(460,'#aeb7c2','Inactive'),(605,'#d9dde2','Missing'),(755,'#d9a1b4','Suspect')]
        if getattr(profile, 'zero', None) is not None:
            legend.append((880,'#3f3f46','Zero'))
        if getattr(profile, 'constant', None) is not None:
            legend.append((880,'#b91c1c','Constant (outline)'))
        for xlegend, color, label in legend:
            p.fillRect(QRectF(xlegend,yy-1,12,12),QColor(color))
            p.drawText(QPointF(xlegend+17,yy+10),label)
        if self.show_features and profile.markers:
            self._font(p, 11)
            p.setPen(QColor('#006b75'))
            p.drawText(QPointF(590,yy+25),'+ DRN (outside layer — center)')
            p.setPen(QColor('#be185d'))
            p.drawText(QPointF(845,yy+25),'| HFB')
        if self.contours:
            self._font(p, 11)
            p.setPen(ink)
            p.drawText(QPointF(520,yy+41),f'Level boundaries: step {self.step:g} m (no interpolation)')
        return (x0,y0,s0,z1,sx,sy)

    def _draw_contours(self,p,g,values,valid,x,y):
        self._font(p, 10)
        last_labels = []
        def face(a,b,pa,pb):
            lo, hi = sorted((float(a),float(b)))
            first = math.floor(lo/self.step)+1
            last = math.floor(hi/self.step)
            if first > last:
                return
            p.setPen(QPen(QColor('#253449'),1.3,Qt.DashLine))
            p.drawLine(pa,pb)
            mid = (pa+pb)*.5
            if all(abs(mid.x()-q.x())>52 or abs(mid.y()-q.y())>14 for q in last_labels):
                text = f'{first*self.step:g}' if first == last else f'{first*self.step:g}…{last*self.step:g}'
                p.fillRect(QRectF(mid.x(),mid.y()-11,p.fontMetrics().horizontalAdvance(text)+4,13),QColor(255,255,255,220))
                p.setPen(QColor('#172535'))
                p.drawText(QPointF(mid.x()+2,mid.y()),text)
                last_labels.append(mid)
        for k in range(values.shape[0]):
            for n in range(values.shape[1]-1):
                if valid[k,n] and valid[k,n+1]:
                    hi = min(g.top[k,n],g.top[k,n+1]); lo = max(g.bottom[k,n],g.bottom[k,n+1])
                    if hi>lo:
                        xx=x(g.edges[n+1]); face(values[k,n],values[k,n+1],QPointF(xx,y(lo)),QPointF(xx,y(hi)))
        for k in range(values.shape[0]-1):
            for n in range(values.shape[1]):
                if valid[k,n] and valid[k+1,n] and g.top[k,n]>g.bottom[k,n] and g.top[k+1,n]>g.bottom[k+1,n]:
                    yy=y(g.bottom[k,n]); face(values[k,n],values[k+1,n],QPointF(x(g.edges[n]),yy),QPointF(x(g.edges[n+1]),yy))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.profile is None or self._projection is None:
            return
        x0,y0,s0,z1,sx,sy,factor,offset = self._projection
        pos = (event.position()-QPointF(offset,0))/factor
        s, z = s0+(pos.x()-x0)/sx, z1-(pos.y()-y0)/sy
        g = self.profile.geometry
        hit = g.locate(s,z)
        if hit is not None:
            k,n = hit
            self.picked.emit(k,int(g.rows[n]),int(g.columns[n]),s)

    def natural_export_size(self, width=1920):
        if self.profile is None:
            return (width, 720)
        g = self.profile.geometry
        aspect = (g.top.max()-g.bottom.min())*self.ve/(g.edges[-1]-g.edges[0])
        logical_height = max(320., min(760., 716.*aspect + 200.), 210.+18.*g.top.shape[0])
        return (width, int(math.ceil(logical_height*width/960)))

    def save_png(self,path,size=None):
        if self.profile is None or not self.ready:
            raise RuntimeError('No displayed frame or fixed section scale')
        width,height = map(int,self.natural_export_size() if size is None else size)
        if width < 400 or height < 230 or height/width < .23:
            raise ValueError('Section image size too small')
        image = QImage(width,height,QImage.Format_RGB32)
        painter = QPainter(image)
        try:
            fill, self.fill_panel = getattr(self, 'fill_panel', False), False   # exports keep the true aspect
            try:
                drawn = self.draw(painter,width,height)
            finally:
                self.fill_panel = fill
            if drawn is None:
                raise RuntimeError('Section does not fit image')
        finally:
            painter.end()
        if not image.save(str(path),'PNG'):
            raise OSError(f'Could not write PNG: {path}')


def export_section(canvas, path, pump, baseline=None, *, size=None, mapping=None,
                   percentile=100.):
    path = Path(path)
    canvas.save_png(path,size)
    profile = canvas.profile
    geom = profile.geometry
    source_unit = pump.metadata.length_unit
    values = profile.heads if canvas.mode=='head' else profile.drawdown
    valid = profile.valid if canvas.mode=='head' else profile.drawdown_valid
    clipped = None if values is None or canvas.limits is None else {
        'below':int(np.count_nonzero(valid & (values < canvas.limits[0]))),
        'above':int(np.count_nonzero(valid & (values > canvas.limits[1])))}
    metadata = {
        'view':'section', 'model':canvas.model_name or pump.metadata.name,
        'totim':profile.totim, 'time_index':profile.time_index, 'time_unit':canvas.time_unit,
        'data_mode':canvas.mode, 'color_range':canvas.limits, 'scale_scope':canvas.scale_scope,
        'drawdown_percentile':percentile, 'vertical_exaggeration':canvas.ve,
        'section_scale_policy':canvas.scale_policy, 'section_scale_details':canvas.scale_details,
        'color_clipped_samples':clipped,
        'cell_grid':canvas.cell_grid, 'show_features':canvas.show_features, 'quality_statistics':profile_statistics(profile,pump),
        'contour_interval':canvas.step, 'contour_labels':canvas.contours, 'fill':canvas.fill,
        'nlay':int(geom.top.shape[0]), 'sample_count':len(geom.rows),
        'line':{'kind':geom.line.kind, 'index_1based':None if geom.line.index is None else int(geom.line.index)+1,
                'coordinate_system':'local model, SW origin, X east, Y north',
                'start':geom.start,'end':geom.end,'clipped_start':geom.clipped_start,'clipped_end':geom.clipped_end,
                'distance_range':(float(geom.edges[0]),float(geom.edges[-1]))},
        'length_unit':source_unit, 'display_length_unit':'m',
        'length_unit_convention':'Values are interpreted as metres by project convention; LENUNI=0 does not establish the length unit.',
        'source_files':pump.metadata.source_files, 'head_source_format':pump.metadata.source_format,
        'head_source_path':str(getattr(pump.heads,'path','') or ''),
        'baseline_source_files':None if baseline is None else baseline.metadata.source_files,
        'baseline_source_format':None if baseline is None else baseline.metadata.source_format,
        'reference':None if baseline is None or canvas.mode!='drawdown' else baseline.metadata.geometry_provenance.get('reference_label','User-supplied reference heads'),
        'baseline_time_index':None if baseline is None or mapping is None else mapping.baseline_index(profile.time_index,pump,baseline),
        'warnings':list(pump.metadata.warnings)+list(geom.warnings)+list(geom.features.warnings),
    }
    if getattr(pump.metadata, 'quantity', None) == 'concentration':
        # Do not advertise concentrations as heads or compare them with elevations.
        metadata['data_mode'] = 'concentration'
        metadata['quantity_units'] = pump.metadata.quantity_units
        metadata['component_id'] = getattr(pump.metadata, 'transport_component_id', None)
        metadata['concentration_source_format'] = metadata.pop('head_source_format')
        metadata['concentration_source_path'] = metadata.pop('head_source_path')
        metadata['concentration_percentile'] = metadata.pop('drawdown_percentile')
        stats = metadata['quality_statistics']
        stats['concentration_source_path'] = stats.pop('head_source_path')
        stats.pop('checked_layers', None)
        for row in stats['layers']:
            row.pop('below_bottom_head', None)
            row.pop('suspect_head', None)
            for old, new in (('raw_head', 'raw_concentration'), ('shown_head', 'shown_concentration'),
                             ('head_missing_other', 'concentration_missing_other'),
                             ('zero_heads', 'zero_concentrations')):
                row[new] = row.pop(old)
    path.with_suffix(path.suffix+'.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    return path


class SectionPanel(QWidget):
    line_requested = Signal(object)
    picking_changed = Signal(bool)
    scale_changed = Signal()
    fit_requested = Signal()

    def __init__(self,parent=None,font_family=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.kind = QComboBox()
        for label,kind in [('Row','row'),('Column','column'),('Two points on map','segment')]:
            self.kind.addItem(label,kind)
        self.index = QSpinBox(); self.index.setMinimum(1)
        self.pick = QPushButton('Select two points'); self.pick.setCheckable(True)
        self.fill = QCheckBox('Fill'); self.fill.setChecked(True)
        self.labels = QCheckBox('Contour labels')
        self.cell_grid = QCheckBox('Cell boundaries')
        self.features = QCheckBox('DRN/HFB'); self.features.setChecked(True)
        self.scale = QComboBox()
        for label, mode in [('Robust Δh','robust'),('Global Δh (QC)','global'),('Legacy scale D','legacy'),('Manual Δh','manual')]:
            self.scale.addItem(label,mode)
        self.scale.setToolTip('Section-only scale; manual limits are set in the main scale controls')
        self.scale.currentIndexChanged.connect(lambda *_: self.scale_changed.emit())
        self.fit_button = QPushButton('Fit section')
        self.fit_button.setToolTip('Resize the bottom panel so the whole section (distance axis and legend) is visible')
        self.fit_button.clicked.connect(lambda *_: self.fit_requested.emit())
        for widget in (self.kind,self.index,self.pick,self.fill,self.labels,self.cell_grid,self.features,self.scale,self.fit_button): controls.addWidget(widget)
        controls.addStretch(1)
        layout.addLayout(controls)
        self.status = QLabel('Open a model'); self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.canvas = SectionCanvas(self,font_family)
        self.canvas.fill_panel = True      # live panel fills its area; PNG export keeps the true aspect
        layout.addWidget(self.canvas,1)
        self.dataset = None
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.index.valueChanged.connect(self._emit_line)
        self.pick.toggled.connect(self.picking_changed.emit)
        self.fill.toggled.connect(self._display_changed)
        self.labels.toggled.connect(self._display_changed)
        self.cell_grid.toggled.connect(self._display_changed)
        self.features.toggled.connect(self._display_changed)
        self.pick.setEnabled(False)
        self.index.setEnabled(False)

    def bind(self,dataset):
        self.dataset = dataset
        self._kind_changed()

    def _kind_changed(self,*_):
        kind = self.kind.currentData()
        self.pick.setChecked(False)
        self.pick.setEnabled(self.dataset is not None and kind=='segment')
        self.index.setEnabled(self.dataset is not None and kind!='segment')
        if self.dataset is not None and kind != 'segment':
            self.index.blockSignals(True)
            self.index.setMaximum(self.dataset.grid.nrow if kind=='row' else self.dataset.grid.ncol)
            self.index.blockSignals(False)
            self._emit_line()
        elif kind=='segment':
            self.status.setText('Select two points, then click two distinct locations on the map')

    def _emit_line(self,*_):
        if self.dataset is None: return
        kind = self.kind.currentData()
        if kind != 'segment':
            self.line_requested.emit(SectionLine(kind,self.index.value()-1))

    def _display_changed(self,*_):
        self.canvas.fill = self.fill.isChecked()
        self.canvas.contours = self.labels.isChecked()
        self.canvas.cell_grid = self.cell_grid.isChecked()
        self.canvas.show_features = self.features.isChecked()
        self.canvas.update()
