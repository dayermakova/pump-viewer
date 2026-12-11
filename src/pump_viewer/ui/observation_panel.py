"""Observations tab: point table + time-series plot (Stage 2).

The plot is painted with QPainter (same approach as the budget chart) so the
PNG export works headless with an offscreen QGuiApplication. The static plot
is cached in a QImage; moving the time slider repaints only the TOTIM marker.
"""
from __future__ import annotations
from pathlib import Path
import math
import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QComboBox, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QAbstractItemView, QSplitter, QFileDialog,
                               QHeaderView)
from pump_viewer.analysis.timeseries import match_pairs, fit_metrics, write_series_csv

NO_POINTS = 'No observation points found'
SIM_COLOUR = QColor('#1d4ed8')
OBS_COLOUR = QColor('#dc2626')
TOTIM_COLOUR = QColor('#f59e0b')



def _axis_title(series):
    if series.mode == 'drawdown':
        return 'Δh, m'
    if series.mode in ('concentration', 'compaction', 'subsidence'):
        from pump_viewer.analysis.timeseries import quantity_name
        return f'{quantity_name(series.mode)}, {series.units}'
    return 'Head, m'

def _nice_ticks(lo, hi, n=5):
    if not np.isfinite(lo) or not np.isfinite(hi):
        return []
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=raw)
    start = math.ceil(lo / step) * step
    return [start + i * step for i in range(int((hi - start) / step) + 1)]


def paint_series(p, w, h, *, title, subtitle, series=None, observed=None, totim=None,
                 font_family='DejaVu Sans', empty_text=None):
    """Paint the whole plot (static part + TOTIM marker if totim is given)."""
    p.fillRect(0, 0, w, h, QColor('white'))
    p.setPen(QColor('#172535'))
    p.setFont(QFont(font_family, 11, QFont.Bold))
    p.drawText(QRectF(12, 4, w - 24, 22), Qt.AlignLeft | Qt.AlignVCenter, title)
    p.setFont(QFont(font_family, 9))
    p.drawText(QRectF(12, 24, w - 24, 18), Qt.AlignLeft | Qt.AlignVCenter, subtitle)
    left, right, top, bottom = 70, w - 18, 50, h - 42
    if series is None or empty_text:
        p.setPen(QColor('#64748b'))
        p.drawText(QRectF(0, top, w, bottom - top), Qt.AlignCenter, empty_text or 'Select a point or a cell')
        return None
    t = np.asarray(series.times, float)
    v = np.asarray(series.values, float)
    vals = [v[np.isfinite(v)]]
    if observed is not None and len(observed[0]):
        vals.append(np.asarray(observed[1], float)[np.isfinite(np.asarray(observed[1], float))])
    allv = np.concatenate(vals) if vals else np.empty(0)
    if not allv.size:
        p.setPen(QColor('#64748b'))
        p.drawText(QRectF(0, top, w, bottom - top), Qt.AlignCenter,
                   'No valid values: cell dry / inactive / missing at all stored times')
        return None
    y0, y1 = float(allv.min()), float(allv.max())
    pad = max((y1 - y0) * 0.08, 1e-3)
    y0, y1 = y0 - pad, y1 + pad
    x0, x1 = float(t.min()), float(t.max())
    if x1 <= x0:
        x1 = x0 + 1.0
    fx = lambda x: left + (x - x0) / (x1 - x0) * (right - left)
    fy = lambda y: bottom - (y - y0) / (y1 - y0) * (bottom - top)
    p.setPen(QPen(QColor('#e2e8f0'), 1))
    p.setFont(QFont(font_family, 8))
    for yt in _nice_ticks(y0, y1):
        p.setPen(QPen(QColor('#e2e8f0'), 1)); p.drawLine(QPointF(left, fy(yt)), QPointF(right, fy(yt)))
        p.setPen(QColor('#334155')); p.drawText(QRectF(0, fy(yt) - 8, left - 6, 16), Qt.AlignRight | Qt.AlignVCenter, f'{yt:g}')
    for xt in _nice_ticks(x0, x1, 6):
        p.setPen(QPen(QColor('#e2e8f0'), 1)); p.drawLine(QPointF(fx(xt), top), QPointF(fx(xt), bottom))
        p.setPen(QColor('#334155')); p.drawText(QRectF(fx(xt) - 30, bottom + 3, 60, 14), Qt.AlignCenter, f'{xt:g}')
    p.setPen(QPen(QColor('#334155'), 1))
    p.drawRect(QRectF(left, top, right - left, bottom - top))
    p.drawText(QRectF(left, h - 22, right - left, 16), Qt.AlignCenter, f'TOTIM, {series.time_unit}')
    p.save(); p.translate(14, (top + bottom) / 2); p.rotate(-90)
    p.drawText(QRectF(-80, -10, 160, 16), Qt.AlignCenter, _axis_title(series))
    p.restore()
    # simulated: solid line, gaps at missing values
    p.setPen(QPen(SIM_COLOUR, 2))
    run = []
    for x, y in zip(t, v):
        if np.isfinite(y):
            run.append(QPointF(fx(x), fy(y)))
        else:
            if len(run) > 1: p.drawPolyline(QPolygonF(run))
            elif len(run) == 1: p.drawEllipse(run[0], 1.5, 1.5)
            run = []
    if len(run) > 1: p.drawPolyline(QPolygonF(run))
    elif len(run) == 1: p.drawEllipse(run[0], 1.5, 1.5)
    has_obs = observed is not None and len(observed[0]) and np.isfinite(np.asarray(observed[1], float)).any()
    if has_obs:
        p.setPen(QPen(OBS_COLOUR, 1.5)); p.setBrush(QColor(255, 255, 255, 0))
        for x, y in zip(*observed):
            if np.isfinite(y):
                p.drawEllipse(QPointF(fx(x), fy(y)), 4, 4)
    # legend
    lx, ly = right - 230, top + 6
    p.fillRect(QRectF(lx, ly, 224, 40 if has_obs else 22), QColor(255, 255, 255, 220))
    p.setPen(QPen(SIM_COLOUR, 2)); p.drawLine(QPointF(lx + 6, ly + 11), QPointF(lx + 30, ly + 11))
    p.setPen(QColor('#172535')); p.drawText(QRectF(lx + 36, ly + 3, 190, 16), Qt.AlignLeft | Qt.AlignVCenter,
                                            f'Model ({series.n_valid}/{len(t)} values)')
    if has_obs:
        n_obs = int(np.isfinite(np.asarray(observed[1], float)).sum())
        p.setPen(QPen(OBS_COLOUR, 1.5)); p.drawEllipse(QPointF(lx + 18, ly + 30), 4, 4)
        p.setPen(QColor('#172535')); p.drawText(QRectF(lx + 36, ly + 22, 190, 16), Qt.AlignLeft | Qt.AlignVCenter,
                                                f'Observed ({n_obs} values)')
    geom = (left, right, top, bottom, x0, x1)
    if totim is not None:
        draw_totim(p, geom, totim)
    return geom


def draw_totim(p, geom, totim):
    left, right, top, bottom, x0, x1 = geom
    if totim is None or not (x0 <= totim <= x1):
        return
    x = left + (totim - x0) / (x1 - x0) * (right - left)
    p.setPen(QPen(TOTIM_COLOUR, 2, Qt.DashLine))
    p.drawLine(QPointF(x, top), QPointF(x, bottom))
    p.setFont(QFont('DejaVu Sans', 8))
    if x + 125 > right:   # keep the label inside the plot near the right edge
        p.drawText(QRectF(x - 123, top + 2, 120, 14), Qt.AlignRight | Qt.AlignVCenter, f'TOTIM {totim:g}')
    else:
        p.drawText(QRectF(x + 3, top + 2, 120, 14), Qt.AlignLeft | Qt.AlignVCenter, f'TOTIM {totim:g}')


def render_series_png(path, *, title, subtitle, series, observed=None, totim=None, size=(1200, 600)):
    image = QImage(size[0], size[1], QImage.Format_RGB32)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    paint_series(p, size[0], size[1], title=title, subtitle=subtitle, series=series,
                 observed=observed, totim=totim)
    p.end()
    if not image.save(str(path)):
        raise OSError(f'cannot write {path}')
    return path


class SeriesPlot(QWidget):
    """Plot widget; static plot cached, TOTIM marker repainted alone."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(360, 220)
        self.title, self.subtitle = 'Time series', ''
        self.series = None
        self.observed = None
        self.empty_text = None
        self.totim = None
        self._cache = None
        self._geom = None
        self.static_renders = 0   # for tests: TOTIM moves must not rebuild the plot

    def set_content(self, *, title, subtitle, series=None, observed=None, empty_text=None):
        self.title, self.subtitle, self.series = title, subtitle, series
        self.observed, self.empty_text = observed, empty_text
        self._cache = None
        self.update()

    def set_totim(self, totim):
        self.totim = totim
        self.update()

    def resizeEvent(self, event):
        self._cache = None
        super().resizeEvent(event)

    def _render_static(self):
        w, h = max(self.width(), 10), max(self.height(), 10)
        img = QImage(w, h, QImage.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        self._geom = paint_series(p, w, h, title=self.title, subtitle=self.subtitle, series=self.series,
                                  observed=self.observed, empty_text=self.empty_text)
        p.end()
        self._cache = img
        self.static_renders += 1

    def paintEvent(self, event):
        if self._cache is None or self._cache.size() != self.size():
            self._render_static()
        p = QPainter(self)
        p.drawImage(0, 0, self._cache)
        if self._geom is not None:
            p.setRenderHint(QPainter.Antialiasing)
            draw_totim(p, self._geom, self.totim)
        p.end()


class ObservationPanel(QWidget):
    point_selected = Signal(object)      # ObservationPoint or None
    exported = Signal(str)
    plot_cell_requested = Signal()

    COLUMNS = ['ID', 'Type', 'Layer', 'Row', 'Column', 'X, m', 'Y, m', 'Observed', 'Source']

    def __init__(self, parent=None):
        super().__init__(parent)
        self.files = []
        self.points = []
        self.series = None
        self.series_title = ''
        self.current_point = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout()
        self.kind_box = QComboBox(); self.layer_box = QComboBox(); self.point_box = QComboBox()
        for label, w in (('Observation type', self.kind_box), ('Layer', self.layer_box), ('Point', self.point_box)):
            bar.addWidget(QLabel(label)); bar.addWidget(w)
        self.point_box.setMinimumWidth(110)
        self.csv_button = QPushButton('Export CSV')
        self.png_button = QPushButton('Export PNG')
        bar.addStretch(1)
        bar.addWidget(self.csv_button); bar.addWidget(self.png_button)
        lay.addLayout(bar)
        self.info = QLabel(NO_POINTS)
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        split = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.plot = SeriesPlot()
        split.addWidget(self.table); split.addWidget(self.plot)
        split.setStretchFactor(0, 2); split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)
        self.metrics = QLabel('')
        lay.addWidget(self.metrics)
        self.kind_box.currentIndexChanged.connect(self._refill)
        self.layer_box.currentIndexChanged.connect(self._refill)
        self.point_box.currentIndexChanged.connect(self._point_box_changed)
        self.table.itemSelectionChanged.connect(self._table_changed)
        self.csv_button.clicked.connect(lambda: self.export_csv())
        self.png_button.clicked.connect(lambda: self.export_png())
        self.plot.set_content(title='Time series', subtitle='', empty_text=NO_POINTS)

    # -- data -------------------------------------------------------------
    def bind(self, files, nlay):
        self.files = list(files)
        self.points = [pt for f in self.files for pt in f.points]
        kinds = list(dict.fromkeys(f.kind for f in self.files if f.points))
        for box in (self.kind_box, self.layer_box):
            box.blockSignals(True); box.clear()
        self.kind_box.addItem('All types', None)
        for k in kinds:
            self.kind_box.addItem(k.capitalize(), k)
        self.layer_box.addItem('All layers', None)
        for k in range(nlay):
            self.layer_box.addItem(f'L{k + 1}', k)
        if kinds:   # default: the first kind with points (head on external-project), not a mix of identical markers
            self.kind_box.setCurrentIndex(1)
        for box in (self.kind_box, self.layer_box):
            box.blockSignals(False)
        lines = []
        for f in self.files:
            name = Path(f.path).name if f.path else '—'
            if f.status == 'ok':
                lines.append(f'{f.kind}: {f.n_points} points, {f.n_observed_values} observed values ({name})')
            else:
                lines.append(f'{f.kind}: {f.status} ({name})')
        self.summary = '; '.join(lines)
        if self.points and not any(p.has_observed for p in self.points):
            self.summary += ' | Locations only: calculated time series available. Import measured heads CSV via Analysis for calibration.'
        self._refill()

    def set_layer_filter(self, layer):
        i = self.layer_box.findData(layer)
        if i >= 0:
            self.layer_box.setCurrentIndex(i)

    def visible_points(self):
        kind = self.kind_box.currentData(); layer = self.layer_box.currentData()
        out = []
        for pt in self.points:
            if kind is not None and pt.kind != kind:
                continue
            if layer is not None and pt.layer != layer:
                continue
            out.append(pt)
        return out

    def _refill(self, *_):
        pts = self.visible_points()
        self.table.blockSignals(True); self.point_box.blockSignals(True)
        self.table.setRowCount(len(pts)); self.point_box.clear()
        self.point_box.addItem('—', None)
        for r, pt in enumerate(pts):
            cells = [pt.name, pt.kind, f'L{pt.layer + 1}' if pt.layer is not None else '—',
                     str(pt.row + 1) if pt.row is not None else '—',
                     str(pt.column + 1) if pt.column is not None else '—',
                     f'{pt.x:.1f}', f'{pt.y:.1f}', str(int(np.isfinite(np.asarray(pt.observed, float)).sum())),
                     Path(pt.source).name]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, pt.id)
                self.table.setItem(r, c, item)
            self.point_box.addItem(pt.name, pt.id)
        self.table.blockSignals(False); self.point_box.blockSignals(False)
        if not self.points:
            self.info.setText(NO_POINTS + (f' — {self.summary}' if getattr(self, 'summary', '') else ''))
        else:
            self.info.setText(f'{len(pts)} of {len(self.points)} points shown | {self.summary}')
        if self.current_point is not None:
            self._mark(self.current_point.id)
        if self.series is None and self.current_point is None:
            self.plot.set_content(title='Observations', subtitle='', empty_text=NO_POINTS if not self.points else
                                  'Select a point in the table or on the map, or use Plot time series for a cell')
        self.filters_changed()

    def filters_changed(self):
        """Hook: the main window re-filters map markers."""

    def point_by_id(self, pid):
        return next((p for p in self.points if p.id == pid), None)

    def _mark(self, pid):
        self.table.blockSignals(True); self.point_box.blockSignals(True)
        self.table.clearSelection()
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.UserRole) == pid:
                self.table.selectRow(r); self.table.scrollToItem(self.table.item(r, 0))
        i = self.point_box.findData(pid)
        self.point_box.setCurrentIndex(max(i, 0))
        self.table.blockSignals(False); self.point_box.blockSignals(False)

    def select_point(self, pid, emit=True):
        pt = self.point_by_id(pid) if pid is not None else None
        self.current_point = pt
        self._mark(pid)
        if emit:
            self.point_selected.emit(pt)

    def _table_changed(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.select_point(self.table.item(rows[0].row(), 0).data(Qt.UserRole))

    def _point_box_changed(self, _i):
        pid = self.point_box.currentData()
        if pid is not None:
            self.select_point(pid)

    # -- plot -------------------------------------------------------------
    def show_loading(self, title):
        self.plot.set_content(title=title, subtitle='Reading all stored time steps…', empty_text='Loading…')

    def show_series(self, series, title, point=None):
        self.series, self.series_title = series, title
        observed = None
        if point is not None and point.has_observed:
            observed = (np.asarray(point.times, float), np.asarray(point.observed, float))
        n = len(series.times)
        missing = n - series.n_valid
        subtitle = (f'{"Δh = baseline − head, m" if series.mode == "drawdown" else _axis_title(series)} | '
                    f'{series.n_valid} of {n} stored steps valid'
                    + (f', {missing} dry/inactive/missing (gaps)' if missing else '')
                    + (' | observed: none in source' if point is not None and observed is None else ''))
        self.plot.set_content(title=title, subtitle=subtitle, series=series, observed=observed)
        if observed is not None:
            m = fit_metrics(match_pairs(series.times, series.values, *observed))
            self.metrics.setText('Metrics unavailable: no coinciding times' if not m['n'] else
                                 f"RMSE {m['rmse']:.4g} m | MAE {m['mae']:.4g} m | Bias {m['bias']:.4g} m | N {m['n']}")
        else:
            self.metrics.setText('Metrics unavailable: no observed values' if point is not None else '')

    def show_message(self, title, text):
        self.series = None
        self.plot.set_content(title=title, subtitle='', empty_text=text)

    def set_totim(self, totim):
        self.plot.set_totim(totim)

    def export_csv(self, path=None):
        if self.series is None:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, 'Export time series CSV', 'timeseries.csv', 'CSV (*.csv)')
            if not path:
                return None
        pt = self.current_point if self.current_point is not None and self.current_point.has_observed else None
        out = write_series_csv(path, self.series, *((pt.times, pt.observed) if pt else (None, None)))
        self.exported.emit(str(out))
        return out

    def export_png(self, path=None):
        if self.series is None:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, 'Export time series PNG', 'timeseries.png', 'PNG (*.png)')
            if not path:
                return None
        out = render_series_png(path, title=self.plot.title, subtitle=self.plot.subtitle, series=self.series,
                                observed=self.plot.observed, totim=self.plot.totim)
        self.exported.emit(str(out))
        return out
