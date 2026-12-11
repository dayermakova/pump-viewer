"""Pump Viewer Gate 2: one shared displayed frame, two persistent QtInteractors."""
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import json
import logging
import weakref
import numpy as np
import pyvista as pv
from PySide6.QtCore import Qt, QTimer, QCoreApplication, QEvent, QThreadPool
from PySide6.QtGui import QAction, QImage, QPainter, QColor, QFont, QFontDatabase
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QDockWidget, QLabel,
    QSlider, QComboBox, QDoubleSpinBox, QPushButton, QFileDialog,
    QMessageBox, QSplitter, QTreeWidget, QTreeWidgetItem, QCheckBox, QToolButton, QStyle, QInputDialog
)
from pyvistaqt import QtInteractor
from vtkmodules.vtkRenderingCore import vtkCellPicker
from .model import open_scenario, FIRST_SAVED_REFERENCE, reference_label, reference_short
from .coordinator import ViewerState, FrameCoordinator, Task
from .view_defaults import default_vertical_exaggeration, choose_block_color_range
from .geometry import map_grid, block_layer, set_values, decode_cell_id, pick_map
from .head_scale import scan_head_ranges
from .contours import (contour_segments, add_contour_labels, contour_label_candidates, thin_contour_labels,
                       label_min_distance, screen_label_distance, visible_candidates, render_window_size)
from .drawdown_scale import scan_drawdown_ranges, choose_drawdown_range
from .scale_geometry import reference_geometry
from .font_resources import bundled_cyrillic_font
from pump_viewer import __display_version__
from pump_viewer.analysis.section import SectionLine, SectionService
from pump_viewer.analysis.section_quality import scan_section_scale, scan_section_head_scale, scale_label
from .section_view import SectionPanel, fixed_section_range, export_section
from .budget_panel import BudgetPanel
from .particle_view import ParticlePanel, export_particles
from .observation_panel import ObservationPanel
from .playback_controller import PlaybackController, SPEEDS, PLAYING, PAUSED, BUFFERING, STOPPED
from pump_viewer.io.observations import load_pmwin_observations
from pump_viewer.analysis.timeseries import cell_time_series, SeriesCache


LOGGER = logging.getLogger(__name__)

def plot_actor(plot, name):
    return plot.actors.get(name)


def detect_cyrillic_font() -> str | None:
    # Prefer the font shipped with the application; retain all historical
    # system locations as fallbacks for source runs and user installations.
    bundled = bundled_cyrillic_font()
    if bundled:
        return bundled
    candidates = (
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/dejavu/DejaVuSans.ttf',
        '/Library/Fonts/Arial Unicode.ttf',
        '/System/Library/Fonts/Supplemental/Arial Unicode.ttf',
        'C:/Windows/Fonts/DejaVuSans.ttf',
        'C:/Windows/Fonts/arial.ttf',
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    return None


def _weak_callback(method):
    """VTK may outlive its Qt window; never let its callback own that window."""
    ref = weakref.WeakMethod(method)
    def callback(*args, **kwargs):
        fn = ref()
        if fn is not None:
            owner = fn.__self__
            import shiboken6
            if shiboken6.isValid(owner) and not getattr(owner, '_closing', False):
                return fn(*args, **kwargs)
    return callback


class MainWindow(QMainWindow):
    def __init__(self, pump=None, baseline=None, mapping=None, parent=None, *,
                 initial_mode="head", initial_layer=0, initial_time_index=0, transport=None):
        super().__init__(parent)
        self.setWindowTitle(f'Pump Viewer {__display_version__}')
        # V1 stage 4: a concentration window shows one MT3DMS component with
        # its own (transport) time axis; ``transport`` = TransportContext.
        self.transport = transport
        self.transport_inventory = transport.inventory if transport is not None else None
        self._transport_windows = {}
        self._closing = False
        self._camera_observer = None
        self._interaction_observers = []
        self.resize(1500, 900)
        self.setAcceptDrops(True)
        self._opened_windows = []
        self._opening_project = False
        self._guided_pmwin = False
        self._budget_deferred = False
        self._budget_loading = False
        self._budget_zones = None
        self._preview_scale = False
        self._preview_no_valid = False
        self._block_build_pending = False
        self._block_build_scheduled = False
        self._scale_pool = QThreadPool(self)
        self._scale_pool.setMaxThreadCount(1)
        self.measurements_path = None
        self._auto_observation = False
        self.state = ViewerState()
        self.source_args = None   # set by the CLI: paths for the stage-8 export worker
        self.baseline_path = None # set by the CLI: provenance of Δh (stage 9.3, EXP-02)
        self.pump = None
        self.baseline = None
        self.mapping = None
        self.bundle = None
        self.map_mesh = None
        self.block_meshes = []
        self.block_actors = []
        self.block_layers = []
        self.block_edges = []
        self._block_clim = None
        self._scale_task = None
        self._scale_pending = False
        self._head_scale_pending = False
        self._head_ranges = None
        self._head_task = None
        self._drawdown_ranges = None
        self._display_clim = None
        self._contour_label_texts = []
        self._contour_label_cache = None  # (levels, candidates, step, colours) of the drawn contours
        self._label_view_key = None
        self._label_timer = QTimer(self)
        self._label_timer.setSingleShot(True)
        self._label_timer.setInterval(120)
        self._label_timer.timeout.connect(_weak_callback(self._relabel_if_view_changed))
        self._cyr_font = detect_cyrillic_font()
        self._cyr_font_family = self._register_cyrillic_font(self._cyr_font)
        self._scalar_title = None
        self._section_geometry = None
        self._section_distance = None
        self._section_points = []
        self._section_profile_bundle = None
        self._section_profile = None
        self._section_head_scale_result = None
        self._section_head_scale_pending = False
        self._section_head_scale_task = None
        self._section_head_scale_error_message = None
        self._section_scale_result = None
        self._section_scale_pending = False
        self._section_scale_task = None
        self._section_scale_error_message = None
        self.section_percentile = 99.8
        self.section_layers = None
        self.coordinator = FrameCoordinator(self)
        self.coordinator.frame_ready.connect(self._apply_frame)
        self.coordinator.error.connect(lambda msg: self.statusBar().showMessage('Frame error: ' + msg))
        self.coordinator.error.connect(self._section_frame_error)
        self.coordinator.busy_changed.connect(self._coordinator_busy)
        self.playback = PlaybackController(self)
        self.playback.request_index.connect(self._playback_request)
        self.playback.prefetch_indices.connect(self.coordinator.prefetch)
        self.playback.state_changed.connect(self._playback_state)
        self.coordinator.error.connect(lambda msg: self.playback.fail(msg) if self.playback.active else None)
        self._setup_ui()
        if pump is not None:
            self.set_dataset(pump, baseline, mapping, initial_mode=initial_mode,
                             initial_layer=initial_layer, initial_time_index=initial_time_index)

    def _register_cyrillic_font(self, font_path):
        """Register the selected font with Qt so QPainter can use bundled glyphs."""
        if not font_path:
            LOGGER.warning('No Cyrillic font found; Russian labels may not render correctly')
            return None
        try:
            font_id = QFontDatabase.addApplicationFont(str(font_path))
            if font_id < 0:
                LOGGER.warning('Qt could not register Cyrillic font: %s', font_path)
                return None
            families = QFontDatabase.applicationFontFamilies(font_id)
            if not families:
                LOGGER.warning('Qt registered font without reporting a family: %s', font_path)
                return None
            return families[0]
        except Exception as exc:
            LOGGER.warning('Could not register Cyrillic font %s: %s', font_path, exc)
            return None

    def _setup_ui(self):
        toolbar = self.addToolBar('Tools')
        toolbar.setMovable(False)
        open_action = QAction('Open PMWIN', self)
        open_action.triggered.connect(self._open_project)
        toolbar.addAction(open_action)
        file_menu = self.menuBar().addMenu('File')
        open_action.setText('Open PMWIN folder…')
        open_action.setShortcut('Ctrl+O')
        file_menu.addAction(open_action)
        natural_action = file_menu.addAction('Open PMWIN with reference heads…')
        natural_action.triggered.connect(self._open_project_with_reference)
        analysis_menu = self.menuBar().addMenu('Analysis')
        reference_action = analysis_menu.addAction('Drawdown reference…')
        reference_action.triggered.connect(self._choose_drawdown_reference)
        export_menu = self.menuBar().addMenu('Export')
        mf6_action = QAction('Open MODFLOW 6', self)
        mf6_action.triggered.connect(self._open_mf6_project)
        file_menu.addAction(mf6_action)
        disv_action = QAction("Open MF6 DISV", self)
        disv_action.triggered.connect(self._open_disv)
        file_menu.addAction(disv_action)
        compare_action = QAction("Compare MF6 scenarios", self)
        compare_action.triggered.connect(self._open_comparison)
        analysis_menu.addAction(compare_action)
        calibration_action = QAction("Calibration", self)
        calibration_action.triggered.connect(self._open_calibration)
        analysis_menu.addAction(calibration_action)
        zone_action = QAction("Zone Budget", self)
        zone_action.triggered.connect(self._open_zonebudget)
        analysis_menu.addAction(zone_action)
        mp_action = QAction("MODPATH 7", self)
        mp_action.triggered.connect(self._open_modpath)
        analysis_menu.addAction(mp_action)
        gis_action = QAction("Contours / GIS", self)
        gis_action.triggered.connect(self._open_gis)
        analysis_menu.addAction(gis_action)
        report_action = QAction("PDF Report", self)
        report_action.triggered.connect(self._open_report)
        analysis_menu.addAction(report_action)
        diag_action = QAction("Diagnostics", self)
        diag_action.triggered.connect(self._open_diagnostics)
        analysis_menu.addAction(diag_action)
        run_action = QAction("Run MODFLOW", self)
        run_action.triggered.connect(self._run_modflow)
        analysis_menu.addAction(run_action)
        for label, mode in [('Export map PNG', 'map'), ('Export 3D PNG', 'block'), ('Export section PNG', 'section')]:
            action = QAction(label, self)
            action.triggered.connect(lambda checked=False, m=mode: self._export_dialog(m))
            export_menu.addAction(action)
        export_menu.addAction('Export animation / video…').triggered.connect(self._open_video_export)
        export_menu.addAction('Export time series to VTK…').triggered.connect(self._open_vtk_export)
        toolbar.addSeparator()
        toolbar.addWidget(QLabel('  Data: '))
        self.mode_box = QComboBox()
        self.mode_box.addItem('Head', 'head')
        self.mode_box.addItem('Drawdown (Δh)', 'drawdown')
        self.mode_box.currentIndexChanged.connect(self._change_mode)
        self.mode_box.activated.connect(self._change_mode)
        toolbar.addWidget(self.mode_box)
        self.component_label = QLabel('  Component: '); toolbar.addWidget(self.component_label)
        self.component_box = QComboBox()
        self.component_box.setObjectName('transport_component')
        self.component_box.setEnabled(False)
        self.component_box.activated.connect(self._component_chosen)
        toolbar.addWidget(self.component_box)
        self.units_label = QLabel('  Units: '); toolbar.addWidget(self.units_label)
        self.units_box = QComboBox()
        self.units_box.setMinimumContentsLength(12)
        self.units_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.units_box.setObjectName('deformation_units')
        self.units_box.addItem('m', 'm')
        self.units_box.addItem('mm', 'mm')
        self.units_box.setEnabled(False)
        self.units_box.setToolTip('Display units of compaction / subsidence')
        self.units_box.activated.connect(self._units_chosen)
        toolbar.addWidget(self.units_box)
        toolbar.addWidget(QLabel('  Layer: '))
        self.layer_box = QComboBox()
        self.layer_box.currentIndexChanged.connect(self._change_layer)
        toolbar.addWidget(self.layer_box)
        toolbar.addWidget(QLabel('  Δh scale: '))
        self.scale_box = QComboBox()
        self.scale_box.addItem('layer', 'layer')
        self.scale_box.addItem('global', 'global')
        self.scale_box.addItem('manual', 'manual')
        self.scale_box.currentIndexChanged.connect(self._change_scale_mode)
        toolbar.addWidget(self.scale_box)
        toolbar.addWidget(QLabel('  Pctl: '))
        self.percentile_spin = QDoubleSpinBox()
        self.percentile_spin.setDecimals(1)
        self.percentile_spin.setRange(90.0, 100.0)
        self.percentile_spin.setSingleStep(0.5)
        self.percentile_spin.setValue(100.0)
        self.percentile_spin.setSuffix('%')
        self.percentile_spin.setToolTip('100% = exact range, below 100% = robust central percentile')
        self.percentile_spin.valueChanged.connect(self._change_percentile)
        toolbar.addWidget(self.percentile_spin)
        self.map_contour_labels = QCheckBox('Map contour labels')
        self.map_contour_labels.setChecked(True)
        self.map_contour_labels.toggled.connect(self._refresh_contours)
        self.show_observations = QCheckBox('Show observations')
        self.show_observations.setChecked(True)
        self.show_observations.toggled.connect(lambda *_: self._draw_observation_markers())
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        view_toolbar = self.addToolBar('View')
        view_toolbar.setMovable(False)
        view_toolbar.addWidget(QLabel('  Vmin: '))
        self.vmin_spin = QDoubleSpinBox()
        self.vmin_spin.setDecimals(3)
        self.vmin_spin.setRange(-1e9, 1e9)
        self.vmin_spin.setValue(0.0)
        self.vmin_spin.valueChanged.connect(self._manual_range_changed)
        view_toolbar.addWidget(self.vmin_spin)
        view_toolbar.addWidget(QLabel('  Vmax: '))
        self.vmax_spin = QDoubleSpinBox()
        self.vmax_spin.setDecimals(3)
        self.vmax_spin.setRange(-1e9, 1e9)
        self.vmax_spin.setValue(1.0)
        self.vmax_spin.valueChanged.connect(self._manual_range_changed)
        view_toolbar.addWidget(self.vmax_spin)
        self.contour_units_label = QLabel('  Contours (m): ')
        view_toolbar.addWidget(self.contour_units_label)
        self.contour_step = QDoubleSpinBox()
        self.contour_step.setObjectName('contour_step')
        self.contour_step.setDecimals(2)
        self.contour_step.setRange(0.05, 1000.)
        self.contour_step.setValue(1.0)
        self.contour_step.valueChanged.connect(self._refresh_contours)
        view_toolbar.addWidget(self.contour_step)
        view_toolbar.addWidget(QLabel('  VE: '))
        self.ve_spin = QDoubleSpinBox()
        self.ve_spin.setRange(0.1, 100.)
        self.ve_spin.setDecimals(1)
        self.ve_spin.setSingleStep(0.5)
        self.ve_spin.setValue(20.)
        self.ve_spin.setToolTip('Vertical exaggeration for block and section')
        self.ve_spin.valueChanged.connect(self._change_ve)
        view_toolbar.addWidget(self.ve_spin)
        view_toolbar.addWidget(self.map_contour_labels)
        view_toolbar.addWidget(self.show_observations)
        # 9.4D: third toolbar row so nothing is pushed into an overflow menu at 1280x720
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        layout_toolbar = self.addToolBar('3D / layout')
        layout_toolbar.setObjectName('layout_toolbar')
        for t in (toolbar, view_toolbar, layout_toolbar):
            t.setMovable(False)
        layout_toolbar.addWidget(QLabel('  3D colors: '))
        self.block_color_scope = QComboBox()
        self.block_color_scope.addItem('Match map', 'map')
        self.block_color_scope.addItem('Full range', 'full')
        self.block_color_scope.setToolTip('3D block colour limits: selected map layer or all layers and saved times')
        self.block_color_scope.currentIndexChanged.connect(self._change_block_color_scope)
        layout_toolbar.addWidget(self.block_color_scope)
        self.block_scope = QComboBox()
        self.block_scope.addItem('All layers', True)
        self.block_scope.addItem('Selected layer only', False)
        self.block_scope.currentIndexChanged.connect(self._change_block_scope)
        layout_toolbar.addWidget(self.block_scope)
        self.cut_button = QPushButton('¼ cut: on')
        self.cut_button.setCheckable(True)
        self.cut_button.setChecked(True)
        self.cut_button.toggled.connect(self._change_cut)
        layout_toolbar.addWidget(self.cut_button)
        self.reset_camera_button = QPushButton('Fit map')
        self.reset_camera_button.clicked.connect(self._reset_map_camera)
        layout_toolbar.addWidget(self.reset_camera_button)
        # V1 stage 9.4C/D: 3D colour mode, Fit 3D, maximise views, collapse bottom panel
        self.fit_block_button = QPushButton('Fit 3D')
        self.fit_block_button.setToolTip('Fit the whole 3D block (VE is not changed)')
        self.fit_block_button.clicked.connect(self.fit_block)
        layout_toolbar.addWidget(self.fit_block_button)
        self.block_mode_box = QComboBox()
        self.block_mode_box.setObjectName('block_color_mode')
        self.block_mode_box.addItem('Quantitative field', 'field')
        self.block_mode_box.addItem('Layer geometry', 'geometry')
        self.block_mode_box.setToolTip('3D colours: the physical field (numeric scale) or the layer NUMBER '
                                       '(neutral colours, not lithology)')
        self.block_mode_box.currentIndexChanged.connect(lambda _i: self._apply_layer_style(render=True))
        layout_toolbar.addWidget(self.block_mode_box)
        self.max_map_button = QPushButton('⤢ Map'); self.max_map_button.setCheckable(True)
        self.max_map_button.setToolTip('Maximise the map (toggle)')
        self.max_map_button.toggled.connect(lambda on: self.maximize_view('map' if on else None))
        layout_toolbar.addWidget(self.max_map_button)
        self.max_block_button = QPushButton('⤢ 3D'); self.max_block_button.setCheckable(True)
        self.max_block_button.setToolTip('Maximise the 3D view (toggle)')
        self.max_block_button.toggled.connect(lambda on: self.maximize_view('3d' if on else None))
        layout_toolbar.addWidget(self.max_block_button)
        self.collapse_button = QPushButton('▾ Panels'); self.collapse_button.setCheckable(True)
        self.collapse_button.setToolTip('Collapse the bottom panel to its tab row (toggle)')
        self.collapse_button.toggled.connect(self.collapse_bottom)
        layout_toolbar.addWidget(self.collapse_button)
        self.layer_visible = None
        self.layer_opacity = None

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(4, 2, 4, 2)      # 9.4D: views keep the height
        layout.setSpacing(2)
        self.splitter = QSplitter(Qt.Horizontal)
        # Keep annotations in the Qt layout, not inside the VTK viewport.
        # Corner-anchored and viewport-anchored VTK actors can overlap when
        # the render area is shallow (especially above the bottom docks).
        self.map_plot, self.map_title, self.map_subtitle = self._create_view('Map')
        self.block_plot, self.block_title, self.block_subtitle = self._create_view('3D block')
        self.splitter.setSizes([770, 630])
        layout.addWidget(self.splitter, stretch=1)
        timeline = QHBoxLayout()
        # Time playback controls sit next to the TOTIM slider (V1 stage 3).
        def tool(name, icon, tip):
            b = QToolButton()
            b.setObjectName(name)
            b.setIcon(self.style().standardIcon(icon))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setAutoRaise(True)
            timeline.addWidget(b)
            return b
        self.prev_button = tool('playback_prev', QStyle.SP_MediaSkipBackward, 'Previous saved step')
        self.play_button = tool('playback_play', QStyle.SP_MediaPlay, 'Play')
        self.stop_button = tool('playback_stop', QStyle.SP_MediaStop, 'Stop (first saved step)')
        self.next_button = tool('playback_next', QStyle.SP_MediaSkipForward, 'Next saved step')
        self.speed_box = QComboBox()
        self.speed_box.setObjectName('playback_speed')
        for v in SPEEDS:
            self.speed_box.addItem(f'{v} step/s' if v == 1 else f'{v} steps/s', v)
        self.speed_box.setCurrentIndex(SPEEDS.index(5))
        timeline.addWidget(self.speed_box)
        self.loop_box = QCheckBox('Loop')
        self.loop_box.setObjectName('playback_loop')
        timeline.addWidget(self.loop_box)
        self.frame_label = QLabel('Frame — / —')
        self.frame_label.setObjectName('playback_frame')
        timeline.addWidget(self.frame_label)
        self.saved_totim_label = QLabel('Saved TOTIM:')
        timeline.addWidget(self.saved_totim_label)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setObjectName('time_slider')
        self.slider.setRange(0, 0)
        self.slider.setTracking(False)
        self.slider.sliderMoved.connect(self._preview_time)
        self.slider.valueChanged.connect(self._time_requested)
        self.slider.sliderReleased.connect(lambda: QTimer.singleShot(0, self, _weak_callback(self._immediate_time)))
        timeline.addWidget(self.slider, stretch=1)
        self.time_label = QLabel('—')
        timeline.addWidget(self.time_label)
        layout.addLayout(timeline)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(65)
        self.timer.timeout.connect(self._immediate_time)
        self.slider.sliderPressed.connect(self.timer.stop)
        self.slider.sliderPressed.connect(lambda: self.playback.manual_seek(self.slider.value()))
        self.prev_button.clicked.connect(lambda: self.playback.step(-1))
        self.next_button.clicked.connect(lambda: self.playback.step(+1))
        self.play_button.clicked.connect(self._toggle_fixed_playback)
        self.stop_button.clicked.connect(self.playback.stop)
        self.speed_box.currentIndexChanged.connect(lambda _i: self.playback.set_speed(self.speed_box.currentData()))
        self.loop_box.toggled.connect(self.playback.set_loop)
        self._set_playback_enabled(False)

        self.project_dock = QDockWidget('Model / layers', self)
        self.project_tree = QTreeWidget()
        self.project_tree.setHeaderHidden(True)
        self.project_dock.setWidget(self.project_tree)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.project_dock)

        self.selection_dock = QDockWidget('Selected cell', self)
        self.selection_label = QLabel('Select a cell on the map or block')
        self.selection_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.selection_label.setMargin(12)
        self.selection_label.setAlignment(Qt.AlignTop)
        self.selection_label.setWordWrap(True)          # POR-03: long source names wrap
        self.selection_label.setMaximumWidth(340)
        selection_box = QWidget()
        selection_layout = QVBoxLayout(selection_box)
        selection_layout.setContentsMargins(0, 0, 0, 0)
        selection_layout.addWidget(self.selection_label, 1)
        self.plot_series_button = QPushButton('Plot time series')
        self.plot_series_button.setToolTip('Head or Δh of the selected cell over all stored time steps')
        self.plot_series_button.setEnabled(False)
        self.plot_series_button.clicked.connect(self.plot_selected_cell)
        selection_layout.addWidget(self.plot_series_button)
        self.selection_dock.setWidget(selection_box)
        self.addDockWidget(Qt.RightDockWidgetArea, self.selection_dock)

        self.section_dock = QDockWidget('Vertical section', self)
        self.section_dock.setObjectName('section_dock')
        self.section_panel = SectionPanel(self.section_dock, self._cyr_font_family)
        self.section_dock.setWidget(self.section_panel)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.section_dock)
        self.resizeDocks([self.section_dock], [330], Qt.Vertical)
        self.section_panel.line_requested.connect(self._set_section_line_from_ui)
        self.section_panel.picking_changed.connect(self._section_picking_changed)
        self.section_panel.canvas.picked.connect(self._section_cell_picked)
        self.section_panel.scale_changed.connect(self._section_scale_changed)
        self.section_panel.fit_requested.connect(self.fit_section)
        self.section_dock.setFeatures(self.section_dock.features() & ~QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.budget_dock = QDockWidget('Water budget', self)
        self.budget_dock.setObjectName('budget_dock')
        self.budget_panel = BudgetPanel()
        self.budget_dock.setWidget(self.budget_panel)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.budget_dock)
        self.tabifyDockWidget(self.section_dock, self.budget_dock)
        self.section_dock.raise_()
        self.budget_dock.setFeatures(self.budget_dock.features() & ~QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.budget_panel.step_changed.connect(self._budget_step_changed)
        self.particle_dock = QDockWidget("Particles / pathlines", self)
        self.particle_dock.setObjectName("particle_dock")
        self.particle_panel = ParticlePanel(self)
        self.particle_dock.setWidget(self.particle_panel)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.particle_dock)
        self.tabifyDockWidget(self.section_dock, self.particle_dock)
        self.section_dock.raise_()
        self.resizeDocks([self.section_dock], [390], Qt.Vertical)
        self.section_dock.visibilityChanged.connect(
            lambda shown: self._refresh_section() if shown and getattr(self, '_section_dirty', False) else None)
        self.budget_dock.visibilityChanged.connect(lambda shown: self._sync_budget_to_display() if shown else None)
        self.particle_dock.setFeatures(self.particle_dock.features() & ~QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.particle_panel.enabled.toggled.connect(self._particle_budget_requested)
        self.observation_dock = QDockWidget('Observations', self)
        self.observation_dock.setObjectName('observation_dock')
        self.observation_panel = ObservationPanel(self)
        self.observation_dock.setWidget(self.observation_panel)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.observation_dock)
        self.tabifyDockWidget(self.section_dock, self.observation_dock)
        self.section_dock.raise_()
        self.observation_dock.setFeatures(self.observation_dock.features() & ~QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.observation_panel.point_selected.connect(self._observation_selected)
        # V1 stage 7: particle animation + camera orbit (one timer, batched actors)
        from .animation_controller import AnimationController
        from .animation_panel import AnimationPanel
        self.animation = AnimationController(self)
        self.animation_dock = QDockWidget('Animation', self)
        self.animation_dock.setObjectName('animation_dock')
        self.animation_panel = AnimationPanel(self, self.animation)
        self.animation_dock.setWidget(self.animation_panel)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.animation_dock)
        self.tabifyDockWidget(self.section_dock, self.animation_dock)
        self.section_dock.raise_()
        self.animation_dock.setFeatures(self.animation_dock.features() & ~QDockWidget.DockWidgetFeature.DockWidgetClosable)
        from .layers_panel import LayersPanel
        self.layers_dock = QDockWidget('3D layers', self)
        self.layers_dock.setObjectName('layers_dock')
        self.layers_panel = LayersPanel(self)
        self.layers_dock.setWidget(self.layers_panel)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.layers_dock)      # below the model tree
        self.splitDockWidget(self.project_dock, self.layers_dock, Qt.Vertical)
        # 9.4D: panels scroll instead of forcing a tall window (1280x720 must fit without clipping)
        from PySide6.QtWidgets import QScrollArea, QFrame
        for d in (*self.bottom_docks(), self.layers_dock):
            inner = d.widget()
            sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QFrame.NoFrame)
            sa.setWidget(inner); d.setWidget(sa)
        self.resizeDocks([self.project_dock, self.selection_dock], [250, 320], Qt.Horizontal)
        # 9.4D: hide / restore side docks from a View menu
        view_menu = self.menuBar().addMenu('View')
        for d in (self.project_dock, self.selection_dock, self.layers_dock):
            view_menu.addAction(d.toggleViewAction())
        view_menu.addSeparator()
        for dock in self.bottom_docks():
            action = view_menu.addAction(dock.windowTitle())
            action.triggered.connect(lambda checked=False, d=dock: self._show_work_panel(d))
        analysis_menu.addSeparator()
        analysis_menu.addAction('Observations / cell time series').triggered.connect(lambda: self._show_work_panel(self.observation_dock))
        analysis_menu.addAction('Import measured heads CSV…').triggered.connect(self._import_measurements)
        analysis_menu.addAction('Water budget').triggered.connect(lambda: self._show_work_panel(self.budget_dock))
        analysis_menu.addAction('Wells / drains at displayed step').triggered.connect(self._show_flow_cells)
        view_menu.addSeparator()
        for b in (self.max_map_button, self.max_block_button, self.collapse_button):
            act = view_menu.addAction(b.toolTip()); act.triggered.connect(b.toggle)
        help_menu = self.menuBar().addMenu('Help')
        help_menu.addAction('About Pump Viewer').triggered.connect(self.show_about)
        try:
            self._observe_interactor(self.block_plot, 'StartInteractionEvent', self.animation.user_interaction)
        except Exception:
            pass
        self.observation_panel.exported.connect(lambda path: self.statusBar().showMessage(f'Ready | exported {path}'))
        self.observation_panel.filters_changed = _weak_callback(self._draw_observation_markers)
        self.observation_files = []
        self._series_cache = SeriesCache()
        self._series_request = 0
        self._series_pending = None
        self.series_timings = []   # (key, seconds, cached) for the report

        self.statusBar().showMessage('File → Open PMWIN folder… or drop a model folder here.')
        self.map_plot.enable_parallel_projection()
        self.map_plot.view_xy()
        self._map_picking_enabled = False
        self._block_picking_enabled = False
        # Contour labels keep a minimum on-screen spacing: re-place them after
        # zoom/pan/resize (debounced; only label actors are rebuilt).
        try:
            camera = self.map_plot.camera
            self._camera_observer = (camera, camera.AddObserver('ModifiedEvent', _weak_callback(self._schedule_relabel)))
        except Exception:
            pass
        if self.map_plot.iren is not None:
            for event in ('EndInteractionEvent', 'MouseWheelForwardEvent', 'MouseWheelBackwardEvent'):
                try:
                    self._observe_interactor(self.map_plot, event, self._schedule_relabel)
                except Exception:
                    pass
            try:
                self.map_plot.enable_point_picking(
                    callback=_weak_callback(self._map_point_picked),
                    show_message=False,
                    show_point=False,
                    use_picker=True,
                    left_clicking=True,
                )
                self._map_picking_enabled = True
            except (AttributeError, RuntimeError, TypeError):
                self.statusBar().showMessage('Map picking unavailable on this rendering platform')
        if self.block_plot.iren is not None:
            try:
                self._observe_interactor(self.block_plot, 'LeftButtonPressEvent', self._vtk_block_click)
                self._block_picking_enabled = True
            except (AttributeError, RuntimeError, TypeError):
                self.statusBar().showMessage('3D picking unavailable on this rendering platform')
        self._update_scale_controls()

    def _observe_interactor(self, plot, event, method):
        iren = plot.iren
        tag = iren.add_observer(event, _weak_callback(method))
        self._interaction_observers.append((iren, tag))

    def _detach_render_callbacks(self):
        if self._camera_observer is not None:
            camera, tag = self._camera_observer
            self._camera_observer = None
            try:
                camera.RemoveObserver(tag)
            except (AttributeError, RuntimeError):
                pass
        for iren, tag in self._interaction_observers:
            try:
                iren.remove_observer(tag)
            except (AttributeError, RuntimeError, KeyError, TypeError):
                pass
        self._interaction_observers.clear()
        for plot in (self.map_plot, self.block_plot):
            timer = getattr(plot, 'render_timer', None)
            if timer is not None:
                timer.stop()
            band_observer = getattr(plot, '_pv_legend_band_observer', None)
            if band_observer is not None:
                try:
                    plot.ren_win.RemoveObserver(band_observer)
                except (AttributeError, RuntimeError):
                    pass
                plot._pv_legend_band_observer = None
            try:
                plot.disable_picking()
            except (AttributeError, RuntimeError):
                pass

    def _displayed_totim(self):
        if self.pump is None:
            return None
        if self.bundle is not None:
            return self.bundle.totim
        return self.pump.heads.time_axis.by_index(self.state.requested_time_index).totim

    def _show_work_panel(self, dock):
        if self.pump is None:
            QMessageBox.information(self, 'Open a model first', 'Choose File → Open PMWIN folder…')
            return
        self.collapse_button.setChecked(False)
        dock.show(); dock.raise_()
        if dock is self.section_dock:
            self._refresh_section()
        if dock is self.budget_dock:
            self._sync_budget_to_display()
        if dock is self.particle_dock and self._budget_deferred:
            self._ensure_budget()

        if dock is self.observation_dock and self.observation_panel.series is None:
            points = [pt for pt in self.observation_panel.visible_points() if pt.inside and pt.layer is not None]
            if not points:
                self.observation_panel.layer_box.setCurrentIndex(0)
                points = [pt for pt in self.observation_panel.visible_points() if pt.inside and pt.layer is not None]
            if points:
                self.observation_panel.select_point(points[0].id)
            else:
                if self.state.selected_cell is None and self.bundle is not None:
                    k = self.state.primary_layer
                    from pump_viewer.qc import field_validity
                    cells = np.argwhere(field_validity(self.pump, self.bundle.heads).valid[k])
                    if len(cells):
                        i,j = cells[len(cells)//2]
                        self.select_cell(k,int(i),int(j))
                if self.state.selected_cell is not None:
                    self.plot_selected_cell()

    def _ensure_budget(self):
        """Index classic CBC only on demand; keep the loaded model usable on cancel."""
        if not self._budget_deferred:
            return self.budget_panel.project is not None
        if self._budget_loading or self._closing or self.pump is None:
            return False
        from .background import LoadDialog
        from pump_viewer.analysis.work import checkpoint
        from pump_viewer.io.budget import BudgetProject
        pump, zones = self.pump, self._budget_zones
        def load():
            checkpoint('Reading listing and indexing cell-by-cell budget…')
            return BudgetProject.from_dataset(pump, zones_path=zones)
        def dispose(project):
            if project.cbc is not None:
                project.cbc.close()
        self._budget_loading = True
        self.budget_panel.status.setText('Loading water budget…')
        dialog = LoadDialog(self, load, dispose)
        dialog.setWindowTitle('Opening water budget')
        try:
            project = dialog.load()
            if project is None:
                self.budget_panel.status.setText('Budget loading cancelled. Reopen Water budget to retry.')
                return False
            self._budget_deferred = False
            self.budget_panel.set_project(project)
            self._sync_budget_to_display()
            self.particle_panel.refresh()
            return True
        except Exception as exc:
            self.budget_panel.status.setText('Cannot load water budget: ' + str(exc))
            self.statusBar().showMessage('Cannot load water budget: ' + str(exc))
            return False
        finally:
            self._budget_loading = False
            dialog.deleteLater()

    def _particle_budget_requested(self, enabled):
        if enabled and self._budget_deferred:
            self._ensure_budget()
            self.particle_panel.refresh()

    def _clear_flow_cells(self):
        if getattr(self, '_flow_cells_key', None) is not None:
            self.map_plot.remove_actor('saved_wells', render=False)
            self.map_plot.remove_actor('saved_drains', render=False)
            self._flow_cells_key = None

    def _show_flow_cells(self):
        if self.bundle is not None and self._budget_deferred and not self._ensure_budget():
            return
        project = getattr(self.budget_panel, 'project', None)
        cbc = getattr(project, 'cbc', None)
        if self.bundle is None or cbc is None or getattr(cbc, 'domain_only', False):
            QMessageBox.information(self, 'Wells / drains', 'Open a model with saved cell-by-cell budget (CBC) results.')
            return
        self.playback.interrupt()
        k = self.state.primary_layer
        tp = self.pump.heads.time_axis.by_index(self.bundle.time_index)
        key = (tp.kstp, tp.kper)
        if key not in cbc.keys:
            QMessageBox.information(self, 'Wells / drains', 'No saved CBC at the displayed time. Choose another saved step.')
            return
        idx = cbc.keys.index(key)
        from .background import LoadDialog
        def read():
            groups = {'saved_wells': [], 'saved_drains': []}
            for term in cbc.get_terms(idx):
                name = str(term).strip().upper()
                group = 'saved_wells' if name in ('WELLS', 'WEL') else 'saved_drains' if name in ('DRAINS','DRN') else None
                if group:
                    groups[group].extend(np.argwhere(cbc.read_layer(idx,term,k)!=0).tolist())
            return groups
        dlg = LoadDialog(self,read,lambda result:None)
        try:
            groups = dlg.load()
        except Exception as exc:
            QMessageBox.warning(self, 'Cannot read well / drain flows', str(exc)); return
        finally:
            dlg.deleteLater()
        if groups is None: return
        self._clear_flow_cells()
        self._flow_cells_key = (self.bundle.time_index,k)
        counts = []
        for name,color,label in [('saved_wells','#e8590c','WEL cells'),('saved_drains','#13a89e','DRN cells')]:
            cells = sorted(set(map(tuple,groups[name])))
            counts.append(f'{label}: {len(cells)}')
            if cells:
                xyz = np.array([(*self.pump.transform.model_to_world(*self.pump.transform.cell_center(i,j)),0.5) for i,j in cells])
                self.map_plot.add_mesh(pv.PolyData(xyz),color=color,point_size=7,render_points_as_spheres=True,name=name,pickable=False,reset_camera=False,render=False)
        self.map_plot.render()
        QMessageBox.information(self, 'Saved well / drain flow cells', f'L{k+1}, TOTIM {tp.totim:g}: '+', '.join(counts)+'. Orange = WEL; teal = DRN. Markers are nonzero net CBC cells, not individual well IDs. They clear when the layer or saved time changes.')

    def _open_vtk_export(self):
        if self.pump is None:
            QMessageBox.information(self, 'Open a model first', 'Open a structured MODFLOW / PMWIN head model before exporting VTK.')
            return
        if self.transport is not None:
            QMessageBox.information(self, 'VTK export unavailable', 'This version exports hydraulic heads and drawdown from structured DIS models only.')
            return
        if getattr(self, '_vtk_export_dialog', None) is not None:
            return
        try:
            from .vtk_export_dialog import VTKExportDialog
            dialog = VTKExportDialog(self, self.pump, self.baseline, self.mapping,
                                     self.state.displayed_time_index)
        except (ValueError, ImportError) as exc:
            QMessageBox.information(self, 'VTK export unavailable', str(exc))
            return
        video = getattr(self.animation_panel, 'export_dialog', None)
        if video is not None and video.worker.running:
            QMessageBox.information(self, 'Export busy', 'Finish or cancel video export first.')
            dialog.deleteLater()
            return
        self.playback.interrupt()
        if self.coordinator.active or self.coordinator.pool.activeThreadCount() or self._scale_pool.activeThreadCount():
            QMessageBox.information(self, 'Model busy', 'Finish the pending frame or scale calculation before exporting.')
            dialog.deleteLater()
            return
        self.timer.stop()
        self.coordinator.quiesce()
        self._vtk_export_dialog = dialog
        try:
            dialog.exec()
        finally:
            dialog.shutdown()
            self._vtk_export_dialog = None
            dialog.deleteLater()
            if getattr(self, "_vtk_quit_requested", False):
                self._vtk_quit_requested = False
                QTimer.singleShot(0, self.close)

    def _open_video_export(self):
        if self.pump is None:
            QMessageBox.information(self, 'Open a model first', 'Choose File → Open PMWIN folder…')
            return
        if getattr(self, "_vtk_export_dialog", None) is None:
            self.animation_panel.open_export()

    def _open_diagnostics(self):
        from .diagnostics_dialog import DiagnosticsDialog
        source=self.source_args or {}
        project=source.get("modflow") or source.get("pmwin") or ""
        time=self._displayed_totim()
        pmwin=bool(source.get("pmwin"))
        if not project and self.pump is not None:
            from pathlib import Path
            files=[Path(f) for f in self.pump.metadata.source_files]
            dis=next((f for f in files if f.name.lower()=='discret.dat'),None)
            nam=next((f for f in files if f.suffix.lower()=='.nam'),None)
            if dis is not None: project=str(dis.parent); pmwin=True
            elif nam is not None: project=str(nam)
        dialog=DiagnosticsDialog(self,project=project,pmwin=pmwin,layer=self.state.primary_layer+1,time=time)
        if project:
            QTimer.singleShot(0, dialog.refresh)
        dialog.exec(); dialog.deleteLater()

    def _run_modflow(self):
        from .run_dialog import RunDialog
        source = self.source_args or {}
        project = source.get("modflow") or source.get("pmwin") or ""
        dialog = RunDialog(self, project=project, pmwin=bool(source.get("pmwin")))
        dialog.exec()
        dialog.deleteLater()

    def _open_report(self):
        from .report_dialog import ReportDialog
        source = self.source_args or {}
        project = source.get("modflow") or source.get("pmwin") or ""
        pmwin = bool(source.get("pmwin")); time = None
        if self.pump is not None:
            time = self._displayed_totim()
            if not project:
                files = [Path(f) for f in self.pump.metadata.source_files]
                dis = next((f for f in files if f.name.lower() == 'discret.dat'), None)
                nam = next((f for f in files if f.suffix.lower() == '.nam'), None)
                if dis is not None: project = str(dis.parent); pmwin = True
                elif nam is not None: project = str(nam)
        dialog = ReportDialog(self, project=project, pmwin=pmwin, baseline=source.get("baseline") or "", layer=self.state.primary_layer+1, time=time)
        if self.measurements_path:
            dialog.obs.setText(self.measurements_path)
        if self.pump is not None:
            selected = self.state.selected_cell
            dialog.row.setText(str(selected[1]+1 if selected else (self.pump.grid.nrow+1)//2))
            dialog.step.setText(str(self.contour_step.value()))
            budget = self.budget_panel.project
            zone_source = getattr(budget, 'zone_source', None)
            if zone_source and Path(zone_source).is_file():
                dialog.zones.setText(str(zone_source))
        dialog.exec()
        dialog.deleteLater()

    def _open_gis(self):
        from .gis_dialog import GISDialog
        source = self.source_args or {}
        project = source.get('modflow') or source.get('pmwin') or ''
        pmwin = bool(source.get('pmwin'))
        kind = self.state.data_mode
        component = ''
        time = None
        if self.pump is not None:
            md = self.pump.metadata
            if getattr(md, 'quantity', '') == 'concentration':
                kind = 'concentration'
                component = getattr(md, 'transport_component_id', '')
            if not project:
                from pathlib import Path
                files = [Path(f) for f in md.source_files]
                nam = next((f for f in files if f.name.lower() == 'mfsim.nam'), None)
                dis = next((f for f in files if f.name.lower() == 'discret.dat'), None)
                if nam is not None:
                    project = str(nam)
                elif dis is not None:
                    project = str(dis.parent); pmwin = True
            time = self._displayed_totim()
        if kind not in ('head', 'drawdown', 'concentration'):
            kind = 'head'
        dialog = GISDialog(self, project=project, pmwin=pmwin, baseline=source.get('baseline') or '', kind=kind, component=component, layer=self.state.primary_layer+1, time=time)
        if project:
            dialog.step.setText(str(self.contour_step.value()))
            QTimer.singleShot(0, dialog.refresh)
        dialog.exec()
        dialog.deleteLater()

    def _open_modpath(self):
        from .modpath_dialog import ModpathDialog
        source = self.source_args or {}
        dialog = ModpathDialog(self, project=source.get("modflow") or "")
        dialog.exec()
        dialog.deleteLater()

    def _open_zonebudget(self):
        from .zonebudget_dialog import ZoneBudgetDialog
        source = self.source_args or {}
        dialog = ZoneBudgetDialog(self, project=source.get("modflow") or source.get("pmwin") or "",
                                  pmwin=bool(source.get("pmwin")))
        dialog.exec()
        dialog.deleteLater()

    def _open_calibration(self):
        from .calibration_dialog import CalibrationDialog
        source = self.source_args or {}
        dialog = CalibrationDialog(self, project=source.get("modflow") or source.get("pmwin") or "",
                                   pmwin=bool(source.get("pmwin")), time=self._displayed_totim(), layer=self.state.primary_layer+1)
        if self.measurements_path:
            dialog.observations.setText(self.measurements_path)
            QTimer.singleShot(0, dialog.refresh)
        dialog.exec()
        dialog.deleteLater()

    def _open_comparison(self):
        from .scenario_compare import ComparisonDialog
        source = self.source_args or {}
        dialog = ComparisonDialog(self, scenario_a=source.get('modflow') or '',
                                  baseline_a=source.get('baseline') or '')
        dialog.exec()
        dialog.deleteLater()

    def _create_view(self, title):
        panel = QWidget(self.splitter)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        heading, detail = QLabel(title, panel), QLabel('', panel)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        for label in (heading, detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        plot = QtInteractor(panel, off_screen=bool(pv.OFF_SCREEN))
        layout.addWidget(plot, stretch=1)
        self.splitter.addWidget(panel)
        return plot, heading, detail

    def set_dataset(self, pump, baseline=None, mapping=None, *,
                    initial_mode='head', initial_layer=0, initial_time_index=0, prepared_budget=None):
        if self.pump is not None:
            raise RuntimeError('dataset replacement requires reopening the main window')
        if not self._guided_pmwin:
            pump.validate()
        if initial_mode not in ('head', 'drawdown'):
            raise ValueError(f'Unknown data mode: {initial_mode}')
        if initial_mode == 'drawdown' and baseline is None:
            raise ValueError('Drawdown requires a baseline')
        if not 0 <= initial_layer < pump.grid.nlay:
            raise ValueError('Initial layer is outside the model')
        if not 0 <= initial_time_index < len(pump.heads.time_axis):
            raise ValueError('Initial frame is outside the saved time axis')
        self.pump, self.baseline, self.mapping = pump, baseline, mapping
        self.coordinator.bind(pump, baseline, mapping)
        self.state = replace(self.state, generation=self.coordinator.generation,
                             ve=default_vertical_exaggeration(pump.grid),
                             data_mode=initial_mode, primary_layer=initial_layer,
                             requested_time_index=initial_time_index)
        self.ve_spin.blockSignals(True)
        self.ve_spin.setValue(self.state.ve)
        self.ve_spin.blockSignals(False)
        self.layer_box.blockSignals(True)
        for k in range(pump.grid.nlay):
            self.layer_box.addItem(f'L{k+1}', k)
        self.layer_box.setCurrentIndex(initial_layer)
        self.layer_box.blockSignals(False)
        self.mode_box.model().item(1).setEnabled(baseline is not None)
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentIndex(self.mode_box.findData(initial_mode))
        self.mode_box.blockSignals(False)
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(pump.heads.time_axis) - 1)
        self.slider.setValue(initial_time_index)
        self.slider.blockSignals(False)
        self.playback.bind(len(pump.heads.time_axis), initial_time_index)
        self._set_playback_enabled(self.playback.can_play)
        self._update_frame_label(initial_time_index)
        self.project_tree.addTopLevelItem(QTreeWidgetItem([pump.metadata.name]))
        for k in range(pump.grid.nlay):
            self.project_tree.addTopLevelItem(QTreeWidgetItem([f'L{k+1}']))
        self._reference_tree_item = QTreeWidgetItem([reference_label(baseline) if baseline else 'Baseline: absent'])
        self.project_tree.addTopLevelItem(self._reference_tree_item)
        self._update_reference_controls()
        self._bind_transport()
        self.map_mesh = map_grid(pump)
        self.map_plot.add_mesh(
            self.map_mesh, scalars='value', nan_color='lightgray',
            cmap='viridis', show_scalar_bar=False, name='map', reset_camera=False
        )
        self._set_scalar_titles(force=True)
        self.map_plot.view_xy()
        self._reset_map_camera()
        self._north_and_scale()
        self._reset_map_camera()
        self._block_build_pending = self._guided_pmwin and pump.grid.cell_count >= 100000
        if self._block_build_pending:
            self.block_title.setText('3D block — preparing after first map')
        else:
            self._create_block()
        self._apply_mode_defaults(initial_mode)
        self._update_scale_controls()
        self.section_panel.bind(pump)
        if self._guided_pmwin:
            self.section_panel.index.setValue((pump.grid.nrow+1)//2)
        if pump.metadata.source_format == "mf6-gwt":
            self.budget_panel.set_project(None)
            self.budget_panel.dataset = None
            self.budget_dock.setEnabled(False)
            self.budget_panel.status.setText("GWT mass budget not supported; use flow window for water budget")
        else:
            self.budget_dock.setEnabled(True)
            if prepared_budget is None and self._guided_pmwin:
                self._budget_deferred = True
                self.budget_panel.dataset = pump
                self.budget_panel.head_keys = {(p.kstp,p.kper):i for i,p in enumerate(pump.heads.time_axis.points)}
                self.budget_panel.set_project(None)
                self.budget_panel.status.setText('Open Water budget to load saved balance and CBC.')
            elif prepared_budget is None:
                self.budget_panel.bind(pump)
            else:
                project, error = prepared_budget
                self.budget_panel.dataset = pump
                self.budget_panel.head_keys = {(p.kstp,p.kper):i for i,p in enumerate(pump.heads.time_axis.points)}
                self.budget_panel.set_project(project)
                if error: self.budget_panel.status.setText('Budget unavailable: '+error)
        self.particle_panel.bind(pump)
        self._bind_observations(pump)
        tp = pump.heads.time_axis.by_index(initial_time_index)
        if self.budget_panel.project and (tp.kstp,tp.kper) in self.budget_panel.project.keys:
            self.budget_panel.sync_head((tp.kstp,tp.kper))
        self.request_frame(initial_time_index)
        self._update_fixed_playback_controls()

    def _finish_initial_block(self):
        if self._closing or not self._block_build_pending:
            return
        self._block_build_pending = False
        self.statusBar().showMessage('Preparing 3D geometry…')
        try:
            self._create_block()
        except Exception as exc:
            LOGGER.exception('Cannot build 3D block')
            self.block_title.setText('3D block — unavailable')
            self.block_subtitle.setText(str(exc))
            self.statusBar().showMessage('Error | 3D preparation failed; map remains available: ' + str(exc))
        self._update_fixed_playback_controls()
        self._status_ready()

    def _create_block(self):
        self.block_plot.clear()
        self.block_meshes.clear()
        self.block_actors.clear()
        self.block_layers.clear()
        self.block_edges.clear()
        nlay = self.pump.grid.nlay
        if (self.layer_visible is not None and len(self.layer_visible) != nlay) or \
                getattr(self, '_layers_built_for', None) != id(self.pump):
            self.layer_visible = None; self.layer_opacity = None
            self._layers_built_for = id(self.pump)
            if hasattr(self, 'layers_panel'):
                self.layers_panel.build()
        for k in range(self.pump.grid.nlay):
            surface = block_layer(self.pump, k, self.state.ve, self.state.cutaway_enabled, max_cells=max(1,100000//nlay))
            if not surface.n_cells:
                continue
            actor = self.block_plot.add_mesh(
                surface, scalars='value', cmap='viridis', nan_color='lightgray',
                show_scalar_bar=False, name=f'layer{k}', reset_camera=False, opacity=1., render=False
            )
            self.block_meshes.append(surface)
            self.block_actors.append(actor)
            self.block_layers.append(k)
            # Static geological seams, not a wireframe of every MODFLOW cell.
            if int(surface.field_data["pv_source_cells"][0]) > surface.n_cells:
                continue  # sampled cells have artificial seams; do not draw them
            edges = surface.extract_surface().extract_feature_edges(
                feature_angle=45, boundary_edges=True, non_manifold_edges=False,
                manifold_edges=False, feature_edges=True)
            if edges.n_points:
                low = float(np.min(self.pump.grid.botm))
                edges.field_data['original_z'] = (np.asarray(edges.points[:,2])-low)/self.state.ve+low
                edge_actor = self.block_plot.add_mesh(edges, color='#344454', line_width=1,
                    name=f'layer_edges{k}', pickable=False, reset_camera=False, render=False)
                self.block_edges.append((k, edges, edge_actor))
        self._update_block_visibility()
        self._set_scalar_titles(force=True)
        try:
            self.block_plot.add_axes()
        except Exception:
            try:
                self.block_plot.show_axes()
            except Exception:
                pass
        self._add_block_north_and_scale()
        # Look from the removed NE quarter, not from an intact wall.
        center = np.asarray(self.block_plot.center)
        span = max(float(np.sum(self.pump.grid.delr)), float(np.sum(self.pump.grid.delc)))
        angle = np.deg2rad(self.pump.transform.rotation_deg)
        direction = np.array([np.cos(angle)-np.sin(angle), np.sin(angle)+np.cos(angle), .8])
        self.block_plot.camera_position = [center + span*direction, center, (0,0,1)]
        self.block_plot.reset_camera()
        self._protect_block_legend()
        if self.bundle is not None:
            self._render_bundle(self.bundle)
        self.particle_panel.draw()
        if getattr(self, 'animation', None) is not None and self.animation.anim is not None:
            self.animation.block_rebuilt()

    def _update_block_visibility(self):
        for k, actor in zip(self.block_layers, self.block_actors):
            actor.SetVisibility(self.state.all_layers or k == self.state.primary_layer)
        for k, _, actor in self.block_edges:
            actor.SetVisibility(self.state.all_layers or k == self.state.primary_layer)
        if getattr(self, 'block_mode_box', None) is not None:
            self._apply_layer_style()

    def _change_block_scope(self, index):
        self.state = replace(self.state, all_layers=bool(self.block_scope.itemData(index)))
        self._update_block_visibility()
        if self.bundle is not None:
            self._render_bundle(self.bundle)

    def _change_block_color_scope(self, _index):
        if self.bundle is not None:
            self._render_bundle(self.bundle)

    def _block_layer_label(self):
        return 'All layers' if self.state.all_layers else f'L{self.state.primary_layer + 1}'

    def _add_block_north_and_scale(self):
        """Visible world-space references outside the block; independent of VE."""
        p0, p1, north_tip, bar = reference_geometry(self.pump)
        # A raised overlay avoids occlusion by the geological surfaces.
        height = float(np.max(self.pump.grid.top) - np.min(self.pump.grid.botm))
        z_ref = float(np.min(self.pump.grid.botm)) + (1.06 * height) * self.state.ve
        p0[2] = p1[2] = north_tip[2] = z_ref
        vector = north_tip - p0
        try:
            self.block_plot.add_mesh(
                pv.Line(p0, p1), color='#111827', line_width=6,
                name='block_scale_bar', reset_camera=False, pickable=False
            )
            self.block_plot.add_arrows(
                np.array([p0]), np.array([vector]), mag=1., color='#111827',
                name='block_north_arrow', reset_camera=False, pickable=False
            )
            north_label = north_tip + vector / max(float(np.linalg.norm(vector)), 1e-9) * 20.
            self.block_plot.add_point_labels(
                np.array([north_label]), ['N'], font_size=16, text_color='#111827',
                shape_color='white', shape_opacity=0.90, show_points=False,
                always_visible=True, name='block_north_label', reset_camera=False
            )
            self.block_plot.add_point_labels(
                np.array([(p0 + p1) / 2]), [f'{bar:g} m'], font_size=12,
                text_color='#111827', font_file=self._cyr_font,
                shape_color='white', shape_opacity=0.90, show_points=False,
                always_visible=True, name='block_scale_label', reset_camera=False
            )
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            LOGGER.warning('3D north/scale unavailable: %s', exc)

    def _north_and_scale(self):
        """World-space metric references; both endpoints stay west of the grid."""
        p0, p1, north_tip, bar = reference_geometry(self.pump)
        vector = north_tip - p0
        self.map_plot.add_mesh(
            pv.Line(p0, p1), color='#111827', line_width=5,
            name='scale_bar', reset_camera=False, pickable=False
        )
        self.map_plot.add_arrows(
            np.array([p0]), np.array([vector]), mag=1., color='#111827',
            name='north_arrow', reset_camera=False, pickable=False
        )
        label_at = north_tip + vector / max(float(np.linalg.norm(vector)), 1e-9) * 35.
        self.map_plot.add_point_labels(
            np.array([label_at]), ['N'], font_size=16, text_color='#111827',
            show_points=False, always_visible=True, shape='rounded_rect',
            shape_color='white', shape_opacity=0.90, name='north_label', reset_camera=False
        )
        self.map_plot.add_point_labels(
            np.array([(p0 + p1) * 0.5]), [f'{bar:g} m'], font_size=12,
            text_color='#111827', font_file=self._cyr_font,
            show_points=False, always_visible=True, shape='rounded_rect',
            shape_color='white', shape_opacity=0.90, name='scale_label', reset_camera=False
        )

    def _configure_scalar_bar_font(self, actor, title):
        """Optional VTK typography; never prevent display or batch export.

        PyVista 0.49 ScalarBars has []/keys, but no dict.get().  We use the
        vtkScalarBarActor returned directly by Plotter.add_scalar_bar().
        """
        if actor is None:
            LOGGER.warning('Scalar bar %r returned no actor; skipping font setup', title)
            return
        try:
            for prop in (actor.GetTitleTextProperty(), actor.GetLabelTextProperty()):
                if prop is None:
                    continue
                prop.SetColor(0.09, 0.15, 0.21)
                if self._cyr_font:
                    if hasattr(prop, 'SetFontFamily'):
                        prop.SetFontFamily(4)  # VTK_FONT_FILE in VTK 9.7
                    elif hasattr(prop, 'SetFontFamilyToFile'):
                        # Compatibility with lightweight fake text properties.
                        prop.SetFontFamilyToFile()
                    prop.SetFontFile(self._cyr_font)
        except Exception as exc:
            LOGGER.warning('Could not set scalar bar font for %r: %s', title, exc)

    def _set_scalar_titles(self, force=False):
        title = _quantity_title_for(self)
        if not force and self._scalar_title == title:
            return
        for plot, mapper in ((self.map_plot, plot_actor(self.map_plot, 'map')),
                             (self.block_plot, self.block_actors[0] if self.block_actors else None)):
            if mapper is None:
                continue
            band = _legend_band(plot)
            for old_title in list(plot.scalar_bars.keys()):
                if band is not None:
                    band.RemoveViewProp(plot.scalar_bars[old_title])
                plot.remove_scalar_bar(old_title)
            scalar_actor = plot.add_scalar_bar(
                title=title, mapper=mapper.mapper, vertical=False,
                position_x=0.25, position_y=0.035, width=0.55, height=0.08,
                title_font_size=18, label_font_size=14, n_labels=5,
                fmt='%.3g' if _is_deformation_win(self) else '%.2f',   # small m values must not read 0.00
            )
            self._configure_scalar_bar_font(scalar_actor, title)
            try:                                  # 9.4D: opaque protected panel behind the colour bar
                scalar_actor.DrawBackgroundOn()
                bg = scalar_actor.GetBackgroundProperty(); bg.SetColor(1, 1, 1); bg.SetOpacity(1.0)
                scalar_actor.DrawFrameOn(); scalar_actor.GetFrameProperty().SetColor(0.55, 0.6, 0.66)
            except Exception:
                pass
            if band is not None:                  # RC-01: the bar lives in its own viewport band
                try:
                    plot.renderer.RemoveViewProp(scalar_actor)
                    band.AddViewProp(scalar_actor)
                    scalar_actor.SetPosition(0.22, 0.12); scalar_actor.SetPosition2(0.56, 0.80)
                except Exception:
                    pass
        self._scalar_title = title

    def _model_display_name(self):
        """Prefer a single PMWIN *.nam name over the generic directory 'data'."""
        name = str(self.pump.metadata.name)
        if name.lower() not in ('data', 'pmwin'):
            return name
        candidates = set()
        for source in self.pump.metadata.source_files:
            folder = Path(source).parent
            if folder.is_dir():
                candidates.update(f.stem for f in folder.glob('*.nam') if f.is_file())
        if len(candidates) == 1:
            return next(iter(candidates))
        if len(candidates) > 1:
            LOGGER.warning('Several PMWIN namefiles found: %s; using metadata.name', sorted(candidates))
        return name

    def _time_unit_ru(self):
        unit = str(self.pump.heads.time_axis.unit.value)
        return 'days' if unit in ('days', 'day', 'd') else unit

    def _view_name_ru(self, view):
        return 'Map' if view == 'map' else '3D block'

    def _data_name_ru(self):
        if self.transport is not None:
            return self.transport.label
        if self.state.data_mode == 'drawdown' and self.baseline is not None:
            return f'Δh vs {reference_short(self.baseline)}'
        return 'Δh' if self.state.data_mode == 'drawdown' else 'Head'

    def _quantity_title(self):
        return _quantity_title_for(self)

    def _formatted_range(self, rng):
        if rng is None:
            return '—'
        if _is_deformation_win(self):
            return f'({rng[0]:.4g}, {rng[1]:.4g})'
        return f'({rng[0]:.2f}, {rng[1]:.2f})'


    def _grid_step_text(self):
        delr = np.asarray(self.pump.grid.delr, dtype=float)
        delc = np.asarray(self.pump.grid.delc, dtype=float)
        if np.allclose(delr, delr[0]) and np.allclose(delc, delc[0]):
            return f'cell {delr[0]:g}×{delc[0]:g} {self.pump.metadata.length_unit}'
        return f'grid {self.pump.grid.nrow}×{self.pump.grid.ncol}'

    def _update_map_annotation(self, bundle):
        where = ('land surface' if self.transport is not None and self.transport.kind == 'subsidence'
                 else f'L{self.state.primary_layer + 1}')
        banner = f'Map | {where} | {self._data_name_ru()}'
        detail = (
            ('static parameter | ' if _is_static_win(self) else f'TOTIM {bundle.totim:g} {self._time_unit_ru()} | ')
            +
            f'range {self._formatted_range(self._display_clim)}'
        )
        from pump_viewer.qc import legend_html
        self._sync_units_controls()
        cats = self._qc_categories_present()
        notes = []
        if self._preview_scale:
            notes.append('Temporary colour scale: current saved frame only')
        if self._preview_no_valid:
            notes.append('No valid values in this layer at this time')
        if self.state.data_mode == 'drawdown' and self.baseline is not None:
            from html import escape
            notes.append(escape(reference_label(self.baseline)))
        t = self.transport
        if t is not None and t.kind == 'concentration':
            banner += ' · MF6 GWT BETA' if t.component.metadata.get('format') == 'mf6-gwt' else ' · MT3DMS EXPERIMENTAL'
            if t.component.mask is None or not t.component.mask.known:
                notes.append('transport mask unknown (no ICBUND) — active area not confirmed')
        if t is not None and t.kind in ('compaction', 'subsidence'):
            notes.append('sign / accumulation as stored — not confirmed')
            res = t.component.result
            if t.kind == 'compaction' and (self.state.primary_layer + 1) not in tuple(res.layers_present):
                notes.append(f'L{self.state.primary_layer + 1}: Missing (no compaction record)')
        self.map_title.setText(banner)
        self.map_subtitle.setTextFormat(Qt.RichText)
        self.map_subtitle.setText(detail + legend_html(cats) + ''.join(f' | ⚠ {n}' for n in notes))
        block_banner = f'3D block | {self._block_layer_label()} | {self._data_name_ru()}'
        block_detail = ('static parameter' if _is_static_win(self) else f'TOTIM {bundle.totim:g} {self._time_unit_ru()}') + f' | VE ×{self.state.ve:g} | Y = N'
        if self.state.data_mode == 'drawdown' and self.baseline is not None:
            block_detail += ' | ' + reference_label(self.baseline)
        if t is not None and t.kind == 'subsidence':
            block_detail += ' | colour on land surface only'
        clipped = getattr(self, '_block_clipped', 0)
        if clipped:
            block_detail += f' | colour scale clipped: {clipped} cells outside the map range'
        if any('pv_source_cells' in m.field_data and int(m.field_data['pv_source_cells'][0])>m.n_cells for m in self.block_meshes):
            block_detail += ' | LOD: sampled original cells (display only)'
        if self._preview_scale:
            block_detail += ' | Temporary scale: current saved frame only'
        if self._block_build_pending:
            block_banner += ' — preparing after first map'
        self.block_title.setText(block_banner)
        self.block_subtitle.setText(block_detail)

    def _clear_contours(self):
        # add_point_labels uses the suffixed actor names in PyVista. Also
        # handle unsuffixed names for compatibility with other versions.
        for key in ('contours', 'contour_labels', 'contour_labels-labels', 'contour_labels-points'):
            try:
                self.map_plot.remove_actor(key, render=False)
            except (KeyError, ValueError):
                pass

    def _refresh_contours(self, *_):
        self._refresh_section()
        if self.bundle is None or self.pump is None:
            return
        self._draw_contours(self.bundle)
        self.map_plot.render()

    def _draw_contours(self, bundle):
        self._clear_contours()
        self._contour_label_cache = None
        self._contour_label_texts = []
        if self._guided_pmwin and self.playback.active:
            return  # do not rebuild thousands of contours and VTK labels on each animation frame
        k = self.state.primary_layer
        if self.state.data_mode == 'drawdown':
            if bundle.drawdown is None:
                return
            vals = np.ma.getdata(bundle.drawdown[k])
            valid = ~np.ma.getmaskarray(bundle.drawdown[k])
        else:
            vals = bundle.heads[k]
            valid = bundle.valid_mask[k]
        coordinates = []
        lines = []
        labels = []
        label_coords = []
        label_levels = []
        label_candidates = []
        try:
            iterator = contour_segments(self.pump, vals, valid, float(self.contour_step.value()))
            if iterator is None:
                return
            # Suppress contour fragments at the external grid edge. They
            # otherwise appear as dashed white marks where the camera clips.
            gx = float(np.sum(self.pump.grid.delr))
            gy = float(np.sum(self.pump.grid.delc))
            edge = 0.8 * min(float(np.min(self.pump.grid.delr)), float(np.min(self.pump.grid.delc)))
            for level, segs in iterator:
                if len(segs):
                    xy = segs.reshape(-1, 2)
                    origin = np.array([self.pump.transform.x_origin, self.pump.transform.y_origin])
                    angle = np.deg2rad(self.pump.transform.rotation_deg)
                    c, sn = np.cos(angle), np.sin(angle)
                    rot_inv = np.array([[c, sn], [-sn, c]])
                    points_local = ((xy - origin) @ rot_inv.T).reshape(-1, 2, 2)
                    inside = ((points_local[:, :, 0] > edge) & (points_local[:, :, 0] < gx - edge) &
                              (points_local[:, :, 1] > edge) & (points_local[:, :, 1] < gy - edge)).all(axis=1)
                    segs = segs[inside]
                if len(segs) == 0:
                    continue
                offset = len(coordinates)
                points = segs.reshape(-1, 2)
                coordinates.extend(np.column_stack((points, np.full(len(points), 0.1))).tolist())
                lines.extend([[2, offset + 2 * i, offset + 2 * i + 1] for i in range(len(segs))])
                label_levels.append(level)
                label_candidates.append(contour_label_candidates(segs))
        except ValueError as exc:
            self.statusBar().showMessage(f'Contours: {exc}')
            return
        dark_mode = self.state.data_mode == 'drawdown'
        line_color = '#f8fafc' if dark_mode else '#1f2937'
        label_text = '#f8fafc' if dark_mode else '#111827'
        shape_color = '#111827' if dark_mode else 'white'
        self._contour_label_cache = (label_levels, label_candidates, float(self.contour_step.value()),
                                     label_text, shape_color)
        if coordinates:
            contour_mesh = pv.PolyData(np.asarray(coordinates), lines=np.asarray(lines, dtype=np.int64))
            self.map_plot.add_mesh(
                contour_mesh, color=line_color, line_width=1.7,
                name='contours', reset_camera=False, pickable=False, render=False
            )
        self._place_contour_labels(render=False)   # the caller renders once

    def _clear_contour_labels(self):
        for key in ('contour_labels', 'contour_labels-labels', 'contour_labels-points'):
            try:
                self.map_plot.remove_actor(key, render=False)
            except (KeyError, ValueError):
                pass

    def _map_view_key(self):
        if self._closing:
            return None
        try:
            size = render_window_size(self.map_plot)
            if size is None:
                return None
            cam = self.map_plot.camera
            return (round(float(cam.GetParallelScale()), 3), round(float(cam.GetDistance()), 3),
                    tuple(round(float(v), 2) for v in cam.GetFocalPoint()[:2]), size)
        except (AttributeError, RuntimeError):
            return None

    def _place_contour_labels(self, render=True):
        """Place labels with a minimum on-screen spacing for the current zoom."""
        if self._closing:
            return
        self._clear_contour_labels()
        self._contour_label_texts = []
        cache = self._contour_label_cache
        if not cache or not cache[0]:
            return
        levels, candidates, step, label_text, shape_color = cache
        min_distance = screen_label_distance(self.map_plot)
        if min_distance is None:
            min_distance = label_min_distance(self.pump)
        else:
            candidates = visible_candidates(self.map_plot, candidates)
        xy, labels = thin_contour_labels(levels, candidates, step=step, min_distance=min_distance)
        self._contour_label_texts = list(labels)
        self._contour_label_coords = np.asarray(xy, dtype=float).reshape(-1, 2)
        self._contour_label_min_distance = float(min_distance)
        self._label_view_key = self._map_view_key()
        if labels and self.map_contour_labels.isChecked():
            coords = [[float(x), float(y), 0.2] for x, y in xy]
            add_contour_labels(self.map_plot, coords, labels,
                               text_color=label_text, shape_color=shape_color, render=render)

    def _schedule_relabel(self, *_):
        if not self._closing:
            self._label_timer.start()

    def _relabel_if_view_changed(self):
        if self._closing or self._contour_label_cache is None:
            return
        key = self._map_view_key()
        if key is None or key == self._label_view_key:
            return
        self._place_contour_labels()
        self.map_plot.render()

    def _reset_map_camera(self):
        if self.map_mesh is not None:
            self.map_plot.view_xy()
            self.map_plot.reset_camera()

    def request_frame(self, index):
        if self.pump is None or getattr(self, "_vtk_export_dialog", None) is not None:
            return
        self.playback.manual_seek(index)
        self.timer.stop()
        self.state = replace(self.state, requested_time_index=index)
        self.slider.blockSignals(True)
        self.slider.setValue(index)
        self.slider.blockSignals(False)
        self._preview_time(index)
        self.particle_panel.refresh()
        self._refresh_section()
        self.coordinator.request(index)

    def _budget_step_changed(self, key):
        index = self.budget_panel.head_keys.get(key)
        if index is not None and self.slider.value() != index:
            self.slider.setValue(index)

    def _preview_time(self, index):
        if self.pump is None:
            return
        self.playback.manual_seek(index)
        tp = self.pump.heads.time_axis.by_index(index)
        self.time_label.setText(f'TOTIM {tp.totim:g} {self._time_unit_ru()} (requested)')
        if index != self.state.requested_time_index:
            self.coordinator.invalidate()
            self.state = replace(self.state, requested_time_index=index)
            self._refresh_section()

    def _time_requested(self, index):
        if self.pump is None or getattr(self, "_vtk_export_dialog", None) is not None:
            return
        self._preview_time(index)
        self.timer.start()

    def _immediate_time(self):
        self.timer.stop()
        self.request_frame(self.slider.sliderPosition())

    def _scale_scope_text(self):
        if self._preview_scale:
            return 'current saved frame only (fixed scale not ready)'
        if self.state.data_mode == 'head':
            return 'per layer, all saved times'
        labels = {'layer': 'per layer', 'global': 'global', 'manual': 'manual'}
        scope = labels.get(self.state.drawdown_scale_mode, self.state.drawdown_scale_mode)
        percentile = self.state.drawdown_percentile
        kind = 'exact' if percentile >= 100.0 or self.state.drawdown_scale_mode == 'manual' else f'robust {percentile:.1f}%'
        return f'{scope}, {kind}'

    def _block_scale_scope(self):
        if self._preview_scale:
            return 'current saved frame only (fixed scale not ready)'
        if self.block_color_scope.currentData() == 'full':
            return 'All layers, all saved times (full range)'
        if not self.state.all_layers:
            return self._scale_scope_text()
        return f'Match map layer L{self.state.primary_layer + 1} range'

    def _manual_range(self):
        lo = float(self.vmin_spin.value())
        hi = float(self.vmax_spin.value())
        return (lo, hi) if lo <= hi else (hi, lo)

    def _drawdown_scale_label(self):
        pct = self.state.drawdown_percentile
        suffix = '' if pct >= 100.0 else f' (p{pct:.1f})'
        return f'Δh {self.state.drawdown_scale_mode}{suffix}'

    def _update_drawdown_range(self, rerender=True):
        if self.baseline is None:
            return
        rng = choose_drawdown_range(
            self._drawdown_ranges,
            mode=self.state.drawdown_scale_mode,
            layer_index=self.state.primary_layer,
            manual=self._manual_range() if self.state.drawdown_scale_mode == 'manual' else self.state.drawdown_manual_range,
        )
        self.state = replace(self.state, drawdown_range=rng)
        if rerender and self.bundle is not None and self.state.data_mode == 'drawdown':
            self._render_bundle(self.bundle)

    def _invalidate_drawdown_scan(self):
        self._drawdown_ranges = None
        if self.state.drawdown_scale_mode != 'manual':
            self.state = replace(self.state, drawdown_range=None)

    def _apply_frame(self, bundle):
        if getattr(self, "_vtk_export_dialog", None) is not None:
            return
        if (bundle.generation != self.state.generation or bundle.request_id != self.coordinator.sequence
                or bundle.time_index != self.state.requested_time_index):
            return
        if getattr(self, "_flow_cells_key", None) not in (None,(bundle.time_index,self.state.primary_layer)):
            self._clear_flow_cells()
        self.bundle = bundle
        self.state = replace(self.state, displayed_time_index=bundle.time_index)
        tp = self.pump.heads.time_axis.by_index(bundle.time_index)
        if (not self._guided_pmwin or self.budget_panel.project is not None) and (self.budget_panel.isVisible() or (not self._guided_pmwin and not self.playback.active)):
            if self.budget_panel.current_key != (tp.kstp,tp.kper):
                self.budget_panel.sync_head((tp.kstp,tp.kper))
        self._render_bundle(bundle)
        if self._block_build_pending and not self._block_build_scheduled and self._display_clim is not None:
            self._block_build_scheduled = True
            # Let the first map paint before constructing the large VTK block.
            QTimer.singleShot(100, self, _weak_callback(self._finish_initial_block))
        if hasattr(self, 'animation'):
            self.animation.frame_changed(bundle)
        if self.playback.active:
            self._mark_particles_stale()
        else:
            self.particle_panel.refresh()
        self.time_label.setText(f'TOTIM {bundle.totim:g} {self._time_unit_ru()}')
        self.slider.blockSignals(True)
        self.slider.setValue(bundle.time_index)   # the slider follows the displayed step
        self.slider.blockSignals(False)
        self._update_frame_label(bundle.time_index)
        self._update_selection()
        self.playback.frame_displayed(bundle.time_index)
        if self.playback.active or (self.playback.state == PAUSED and
                                    not self.statusBar().currentMessage().startswith(('Computing', 'Error'))):
            self._playback_status()
        if self._head_ranges is None and not self._head_scale_pending and (not self._guided_pmwin or self.state.data_mode == "head"):
            self._start_head_scale()
        if self.baseline is not None and self._drawdown_ranges is None and not self._scale_pending and self.state.drawdown_scale_mode != 'manual':
            if not self._guided_pmwin or self.state.data_mode == 'drawdown':
                self._start_scale()

    def _render_bundle(self, bundle):
        if bundle.time_index != self.state.requested_time_index:
            return
        if getattr(self, '_closing', False) or 'map' not in self.map_plot.actors:
            return  # window closing / no map yet: a late background result must not touch VTK
        self._refresh_section()
        mode = self.state.data_mode
        k = self.state.primary_layer
        if mode == 'drawdown':
            if bundle.drawdown is None:
                return
            values = np.ma.getdata(bundle.drawdown)
            valid = ~np.ma.getmaskarray(bundle.drawdown)
            clim = self.state.drawdown_range
        else:
            values, valid = bundle.heads, bundle.valid_mask
            clim = self._head_ranges[k] if self._head_ranges is not None else None
        self._preview_scale = False
        self._preview_no_valid = False
        preview_full_range = None
        if clim is None:
            if not self._guided_pmwin:
                self.statusBar().showMessage('Computing fixed ' + (self._drawdown_scale_label() if mode == 'drawdown' else f'L{k+1} ' + (self.transport.kind if self.transport is not None else 'head')) + ' scale')
                return
            # Do not keep the map empty until a full-series scan completes.
            # This range is never stored as a fixed scale or used for exports.
            self._preview_scale = not self._fixed_scale_available()
            layer_values = np.asarray(values[k])[valid[k]]
            all_values = np.asarray(values)[valid]
            self._preview_no_valid = not layer_values.size
            if all_values.size:
                preview_full_range = (float(all_values.min()), float(all_values.max()))
            if mode == 'drawdown' and self.state.drawdown_scale_mode == 'global' and preview_full_range is not None:
                clim = preview_full_range
            elif layer_values.size:
                clim = (float(layer_values.min()), float(layer_values.max()))
            else:
                clim = preview_full_range or (0., 1.)
        # Cosmetic only: keep physical values (including small negative drawdown)
        # unchanged, but avoid a meaningless '-0.00' on a two-decimal legend.
        if self.state.data_mode == 'drawdown' and -0.005 < clim[0] < 0.0:
            clim = (0.0, clim[1])
        if clim[0] == clim[1]:
            clim = (clim[0] - 1e-9, clim[1] + 1e-9)
        self._display_clim = clim
        set_values(self.map_mesh, np.asarray(values[k]).reshape(-1), np.asarray(valid[k]).reshape(-1), map_view=True)
        self.map_plot.actors['map'].mapper.scalar_range = clim
        # The all-layer block defaults to the selected map layer's range so
        # aquifer drawdown remains legible on the top surface and cut faces.
        # Full range is an explicit user choice.
        full_range = preview_full_range
        if mode == 'head' and self._head_ranges:
            ranges = [r for r in self._head_ranges if r is not None]
            if ranges:
                full_range = (min(r[0] for r in ranges), max(r[1] for r in ranges))
        elif mode == 'drawdown' and self._drawdown_ranges is not None:
            full_range = self._drawdown_ranges.exact_global_range or self._drawdown_ranges.global_range
        block_clim = choose_block_color_range(
            clim, full_range, scope=self.block_color_scope.currentData())
        if block_clim[0] == block_clim[1]:
            block_clim = (block_clim[0]-1e-9, block_clim[1]+1e-9)
        self._block_clim = block_clim
        for mesh, actor in zip(self.block_meshes, self.block_actors):
            set_values(mesh, values, valid)
            if self.transport is not None and self.transport.kind == 'subsidence':
                set_values(mesh, values, np.zeros_like(valid))   # DEF-01: block body neutral; top drawn below
            actor.mapper.scalar_range = block_clim
        self._block_clipped = _count_clipped(values, valid, block_clim, self.state.all_layers,
                                             self.state.primary_layer)
        self._draw_qc_overlay(values, valid)
        self._set_scalar_titles()
        self._update_map_annotation(bundle)
        self._apply_layer_style()
        self.observation_panel.set_totim(bundle.totim)
        self._draw_contours(bundle)
        self.map_plot.render()
        if not self._block_build_pending:
            self.block_plot.render()
        self._update_fixed_playback_controls()
        self._status_ready()

    def _status_ready(self):
        """Replace a finished 'Computing fixed … scale' notice with a result."""
        message = self.statusBar().currentMessage()
        drawdown = self.state.data_mode == 'drawdown'
        scale_known = (self.state.drawdown_range is not None) if drawdown else (self._head_ranges is not None)
        if self._guided_pmwin and self.bundle is not None:
            if self._preview_scale and not message.startswith('Error'):
                self.statusBar().showMessage(f'TOTIM {self.bundle.totim:g} displayed | Fixed scale is not ready; slider available')
                return
            if self._block_build_pending and not message.startswith('Error'):
                self.statusBar().showMessage(f'TOTIM {self.bundle.totim:g} displayed | Preparing 3D geometry…')
                return
        if not scale_known and message.startswith('Computing fixed'):
            return  # still scanning: keep the notice until the scale arrives
        if (message.startswith('Computing fixed') or message.startswith('Ready')
                or message.startswith('Cancelled') or message.startswith('TOTIM ')
                or message.startswith('Preparing 3D') or message in ('', 'Reading frame…')):
            lo, hi = self._display_clim if self._display_clim is not None else (None, None)
            if lo is None or self.bundle is None:
                self.statusBar().showMessage('Ready')
            else:
                unit = 'Δh' if self.state.data_mode == 'drawdown' else 'head'
                if _is_static_win(self):
                    self.statusBar().showMessage(
                        f'Ready | L{self.state.primary_layer + 1} effective porosity scale {lo:.4g}…{hi:.4g}')
                elif _is_deformation_win(self):
                    self.statusBar().showMessage(
                        f'Ready | {self.transport.kind} scale {lo:.4g}…{hi:.4g} {self.transport.component.units}')
                else:
                    if self.transport is not None and self.transport.kind == 'concentration':
                        unit = f'{self.transport.component.id} concentration'
                    self.statusBar().showMessage(
                        f'Ready | L{self.state.primary_layer + 1} {unit} scale {lo:.2f}…{hi:.2f}')

    def _start_head_scale(self):
        if getattr(self, "_vtk_export_dialog", None) is not None:
            return
        self._head_scale_pending = True
        task = Task((self.state.generation, 'head_scale'), lambda: scan_head_ranges(self.pump))
        self._head_task = task
        task.signals.ready.connect(self._head_scale_ready)
        task.signals.error.connect(self._head_scale_error)
        (self._scale_pool if self._guided_pmwin else self.coordinator.pool).start(task)

    def _is_current_task(self, attr, token):
        task = getattr(self, attr, None)
        return task is not None and getattr(task, 'token', None) == token

    def _finish_task_status(self, state, detail=''):
        """Every background scale scan ends in Ready, Error or Cancelled."""
        if state == 'Ready':
            self._status_ready()
            return
        text = state if not detail else f'{state} | {detail}'
        if state == 'Cancelled':
            current = self.statusBar().currentMessage()
            if not (current.startswith('Computing fixed') or current in ('', 'Reading frame…')):
                return  # nothing was waiting on the cancelled scan
        self.statusBar().showMessage(text)

    def _head_scale_ready(self, payload):
        token, ranges = payload
        if not self._is_current_task('_head_task', token):
            return  # stale scan: a newer task owns the status bar
        self._head_scale_pending = False
        self._head_task = None
        if token[0] != self.state.generation:
            self._finish_task_status('Cancelled', 'head scale scan superseded')
            return
        self._head_ranges = ranges
        if self.bundle is not None:
            self._render_bundle(self.bundle)
        self._finish_task_status('Ready')

    def _head_scale_error(self, token, message):
        if not self._is_current_task('_head_task', token):
            return
        self._head_scale_pending = False
        self._head_task = None
        self._finish_task_status('Error', 'fixed head scale scan failed: ' + message)
        self._refresh_section()
        self.section_panel.status.setText('Fixed head scale error: ' + message)

    def _start_scale(self):
        if getattr(self, "_vtk_export_dialog", None) is not None or self._scale_pending:
            return
        self._scale_pending = True
        percentile = self.state.drawdown_percentile
        task = Task(
            (self.state.generation, 'scale', percentile),
            lambda: scan_drawdown_ranges(self.pump, self.baseline, self.mapping, percentile=percentile),
        )
        self._scale_task = task
        task.signals.ready.connect(self._scale_ready)
        task.signals.error.connect(self._scale_error)
        (self._scale_pool if self._guided_pmwin else self.coordinator.pool).start(task)

    def _scale_ready(self, payload):
        token, result = payload
        if not self._is_current_task('_scale_task', token):
            return  # stale scan: a newer task owns the status bar
        self._scale_pending = False
        self._scale_task = None
        if token[0] != self.state.generation:
            self._finish_task_status('Cancelled', 'Δh scale scan superseded')
            return
        if abs(float(token[2]) - float(self.state.drawdown_percentile)) > 1e-9:
            if self.baseline is not None and self.state.drawdown_scale_mode != 'manual':
                self._start_scale()  # restarted with the current percentile; it reports the result
            else:
                self._finish_task_status('Cancelled', 'Δh scale scan superseded')
            return
        self._drawdown_ranges = result
        self._update_drawdown_range(rerender=True)
        self._finish_task_status('Ready')

    def _scale_error(self, token, message):
        if not self._is_current_task('_scale_task', token):
            return
        self._scale_pending = False
        self._scale_task = None
        self._finish_task_status('Error', 'Δh scale scan failed: ' + message)
        self._refresh_section()
        self.section_panel.status.setText('Fixed scale error Δh: ' + message)

    def _apply_mode_defaults(self, mode):
        target = 0.5 if mode == 'drawdown' else 1.0
        if abs(float(self.contour_step.value()) - target) > 1e-9:
            self.contour_step.setValue(target)

    def _update_scale_controls(self):
        drawdown = self.mode_box.currentData() == 'drawdown'
        has_baseline = self.baseline is not None
        enabled = drawdown and has_baseline
        for widget in (self.scale_box, self.percentile_spin, self.vmin_spin, self.vmax_spin):
            widget.setEnabled(enabled)
        if hasattr(self, 'section_panel'):
            self.section_panel.scale.setEnabled(enabled)
        manual = enabled and (self.scale_box.currentData() == 'manual' or (hasattr(self, 'section_panel') and self.section_panel.scale.currentData() == 'manual'))
        self.vmin_spin.setEnabled(manual)
        self.vmax_spin.setEnabled(manual)
        self.percentile_spin.setEnabled(enabled and not manual)

    def _change_layer(self, index):
        if self.pump is None or index < 0:
            return
        self.playback.interrupt()
        self._clear_flow_cells()
        self.state = replace(self.state, primary_layer=index)
        self._update_block_visibility()
        self.particle_panel.refresh()
        self.observation_panel.set_layer_filter(index)
        if self.state.data_mode == 'drawdown':
            self._update_drawdown_range(rerender=False)
        if self.bundle is not None:
            self._render_bundle(self.bundle)
            self._update_map_annotation(self.bundle)     # e.g. 'Lk: Missing' for compaction (DEF-02)
        self._update_selection()

    def _change_mode(self, index):
        if self.pump is None:
            return
        mode = self.mode_box.itemData(index)
        if mode in ('concentration', 'flow', 'compaction', 'subsidence', 'porosity'):  # 'flow' = legacy key
            # Not a mode of this window's data: open/raise the other source's
            # window (each keeps its own time position) and keep this one as is.
            self.mode_box.blockSignals(True)
            self.mode_box.setCurrentIndex(self.mode_box.findData(self.state.data_mode))
            self.mode_box.blockSignals(False)
            self.switch_data('head' if mode == 'flow' else mode)
            return
        if mode in ('flow_head', 'flow_drawdown'):
            self.mode_box.blockSignals(True)
            self.mode_box.setCurrentIndex(self.mode_box.findData(self.state.data_mode))
            self.mode_box.blockSignals(False)
            self.switch_data('head' if mode == 'flow_head' else 'drawdown')
            return
        self.playback.interrupt()
        if mode not in ('head', 'drawdown') or (mode == 'drawdown' and self.baseline is None):
            return
        if self.state.data_mode == mode:
            return
        self.state = replace(self.state, data_mode=mode)
        self._apply_mode_defaults(mode)
        self._update_scale_controls()
        if self._guided_pmwin and mode == 'head' and self._head_ranges is None and not self._head_scale_pending:
            self._start_head_scale()
        if mode == 'drawdown':
            self._update_drawdown_range(rerender=False)
            if self._drawdown_ranges is None and not self._scale_pending and self.state.drawdown_scale_mode != 'manual':
                self._start_scale()
        self._set_scalar_titles()
        self._update_fixed_playback_controls()
        if self.bundle is not None:
            self._render_bundle(self.bundle)
        self._update_selection()

    def _change_scale_mode(self, index):
        mode = self.scale_box.itemData(index)
        self.state = replace(self.state, drawdown_scale_mode=mode)
        self._update_scale_controls()
        if mode == 'manual':
            self.state = replace(self.state, drawdown_manual_range=self._manual_range())
            if hasattr(self,'section_panel'):
                self.section_panel.scale.setCurrentIndex(self.section_panel.scale.findData('manual'))
        self._update_drawdown_range(rerender=True)
        if self.bundle is not None and self.state.data_mode == 'drawdown' and mode != 'manual' and self._drawdown_ranges is None and not self._scale_pending:
            self._start_scale()

    def _change_percentile(self, value):
        self.state = replace(self.state, drawdown_percentile=float(value))
        self._invalidate_drawdown_scan()
        self._refresh_section()
        if self.baseline is not None and self.state.data_mode == 'drawdown' and self.state.drawdown_scale_mode != 'manual':
            self._start_scale()

    def _manual_range_changed(self, _value):
        manual = self._manual_range()
        self.state = replace(self.state, drawdown_manual_range=manual)
        if self.state.drawdown_scale_mode == 'manual':
            self._update_drawdown_range(rerender=True)
        self._refresh_section()

    def _change_ve(self, value):
        self.state = replace(self.state, ve=value)
        try:     # VIS-03: explain tall blocks; VE is never changed automatically
            self.statusBar().showMessage(
                f'VE ×{value:g}: vertical scale exaggerated {value:g} times — a small block may look like a column; '
                'use Fit 3D to reframe (VE is never changed automatically)', 8000)
        except Exception:
            pass
        if getattr(self, 'animation', None) is not None and self.animation.anim is not None:
            self.animation.tick()     # particles/trails follow VE even while paused
        if self.bundle is not None and self.pump is not None:
            self._update_map_annotation(self.bundle)
            self._apply_layer_style()          # keep the layer legend in geometry mode
        self._refresh_section()
        if not self.block_meshes or self.pump is None:
            return
        low = float(np.min(self.pump.grid.botm))
        for mesh in [*self.block_meshes, *(edge for _, edge, _ in self.block_edges)]:
            original = np.asarray(mesh.field_data['original_z'])
            mesh.points[:, 2] = low + (original - low) * value
            mesh.GetPoints().Modified()
            mesh.Modified()
        for name in ('block_scale_bar', 'block_north_arrow', 'block_north_label', 'block_scale_label'):
            self.block_plot.remove_actor(name, reset_camera=False, render=False)
        self._add_block_north_and_scale()
        self.particle_panel.draw()
        if getattr(self, 'animation', None) is not None and self.animation.anim is not None:
            self.animation.block_rebuilt()
        if self.bundle is not None:
            self._draw_qc_overlay(self.bundle.heads, self.bundle.valid_mask)
        self.block_plot.reset_camera()
        self.block_plot.render()

    def _change_cut(self, enabled):
        self.state = replace(self.state, cutaway_enabled=enabled)
        self.cut_button.setText('¼ cut: on' if enabled else '¼ cut: off')
        if self.pump is not None and not self._block_build_pending:
            self._create_block()

    def _map_point_picked(self, point, *args):
        if self.pump is None or point is None:
            return
        if self.section_panel.pick.isChecked():
            self._section_map_point(point)
            return
        hit = self._observation_hit(float(point[0]), float(point[1]))
        if hit is not None:
            self.observation_panel.select_point(hit.id)
            return
        result = pick_map(self.pump, float(point[0]), float(point[1]), self.state.primary_layer)
        if result is not None:
            self.particle_panel.pick(result)
            self.select_cell(*result)

    def _vtk_block_click(self, *args):
        if self.pump is None:
            return
        if self.block_plot.iren is None:
            return
        interactor = self.block_plot.iren.interactor
        if interactor is None:
            return
        position = interactor.GetEventPosition()
        picker = vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.Pick(position[0], position[1], 0, self.block_plot.renderer)
        cell_id = picker.GetCellId()
        actor = picker.GetActor()
        if cell_id < 0 or actor is None:
            return
        dataset = actor.GetMapper().GetInput()
        if dataset is None:
            return
        ids = dataset.GetCellData().GetArray('source_cell_id')
        if ids is None or cell_id >= ids.GetNumberOfTuples():
            return
        self.select_cell(*decode_cell_id(int(ids.GetTuple1(cell_id)), self.pump.grid))

    def select_cell(self, k, i, j, *, section_distance=None):
        g = self.pump.grid
        if not (0 <= k < g.nlay and 0 <= i < g.nrow and 0 <= j < g.ncol):
            return
        self._section_distance = section_distance
        self.state = replace(self.state, selected_cell=(k, i, j))
        self.plot_series_button.setEnabled(not _is_static_win(self))   # VIS-07 / POR-05
        self._update_selection()

    def _update_selection(self):
        if self.pump is None or self.state.selected_cell is None:
            return
        k, i, j = self.state.selected_cell
        x, y = self.pump.transform.cell_center(i, j)
        x, y = self.pump.transform.model_to_world(x, y)
        lines = [
            f'Layer L{k+1} | row {i+1} | col {j+1}',
            f'X {x:.2f}  Y {y:.2f}',
            f'Top {self.pump.grid.layer_top(k)[i, j]:.4g}',
            f'Bottom {self.pump.grid.layer_bottom(k)[i, j]:.4g}',
            f'IBOUND {int(self.pump.boundaries.ibound[k, i, j])}',
        ]
        if self.transport is not None and self.transport.kind == 'concentration':
            icb = int(self.pump.boundaries.ibound[k, i, j])
            mask = self.transport.component.mask
            if mask is None or not mask.known:
                lines[4] = 'ICBUND unknown (no BTN): transport mask not confirmed'
            else:
                lines[4] = (f'IDOMAIN active mask {icb}' if self.transport.component.metadata.get('format') == 'mf6-gwt' else f'ICBUND {icb}') + (' — constant concentration' if icb < 0 else
                                               ' — inactive transport cell' if icb == 0 else ' — active')
        if self.transport is not None and self.transport.kind == 'subsidence':
            k = 0                                  # land-surface field: no layer
            lines = [f'Land surface | row {i+1} | col {j+1}', f'X {x:.2f}  Y {y:.2f}',
                     f'Top {self.pump.grid.layer_top(0)[i, j]:.4g}']
        if self.bundle is not None:
            b = self.bundle
            if not _is_static_win(self):
                lines.append(f'TOTIM {b.totim:g} {self._time_unit_ru()}')
            qname = self.transport.short if self.transport is not None else 'Head'
            if b.valid_mask[k, i, j]:
                lines.append(f'{qname} {b.heads[k, i, j]:.8g}' + (f' {self.transport.component.units}' if self.transport else ''))
            elif self.transport is not None and self.transport.kind == 'porosity':
                pass                                  # VIS-08: full QC table below
            else:
                lines.append(f'{qname}: ' + (self.transport.invalid_text if self.transport else 'dry / inactive / missing'))
            if self.transport is not None and self.transport.kind == 'porosity':
                lines = [l for l in lines if not l.startswith(f'{qname} ')]
                lines.extend(_porosity_cell_lines(self, k, i, j))
            if b.drawdown is not None:
                if np.ma.getmaskarray(b.drawdown)[k, i, j]:
                    lines.append('Δh: masked')
                else:
                    lines.append(f'Δh {b.drawdown[k, i, j]:.8g}')
        if self._section_distance is not None:
            lines = [f'Layer {k+1} | row {i+1} | column {j+1}',
                     f'Distance along section: {self._section_distance:.10g} m',
                     f'X {x:.2f}  Y {y:.2f}',
                     f'Top elevation {self.pump.grid.layer_top(k)[i,j]:.10g} m',
                     f'Bottom elevation {self.pump.grid.layer_bottom(k)[i,j]:.10g} m',
                     f'IBOUND {int(self.pump.boundaries.ibound[k,i,j])}']
            if self.bundle is not None and self.bundle.time_index == self.state.requested_time_index:
                b = self.bundle
                lines = lines[:6] + [f'TOTIM {b.totim:g} {self._time_unit_ru()}']
                profile = self._section_profile if self._section_profile_bundle is b else None
                if profile is not None:
                    matches = np.flatnonzero((profile.geometry.rows==i) & (profile.geometry.columns==j))
                    if matches.size:
                        n = int(matches[0])
                        qn, qu, bad = (('Head', 'm', 'dry / inactive / missing') if self.transport is None else
                                       (self.transport.short, self.transport.component.units,
                                        self.transport.invalid_text))
                        if profile.suspect[k,n]:
                            lines.append(f'{qn}: suspect (raw {profile.raw_heads[k,n]:.17g} {qu})')
                        elif profile.valid[k,n]:
                            lines.append(f'{qn} {profile.heads[k,n]:.17g} {qu}')
                        else:
                            lines.append(f'{qn}: {bad}')
                        if profile.drawdown is not None:
                            if profile.drawdown_valid[k,n]:
                                lines.append(f'Δh {profile.drawdown[k,n]:.17g} m')
                            elif np.isfinite(profile.raw_drawdown[k,n]):
                                lines.append(f'Δh: suspect (raw {profile.raw_drawdown[k,n]:.17g} m)')
                            else:
                                lines.append('Δh: missing')
                    else:
                        lines.append('Cell outside current section')
                else:
                    lines.append('No section data')
            else:
                lines = lines[:6] + ['No data for selected frame']
        self.selection_label.setText('\n'.join(lines))

    def set_section_line(self, line):
        """Public additive API: set the section without changing the primary layer."""
        if self.pump is None:
            raise ValueError('Open a model first')
        geometry = SectionService.geometry(self.pump, line)
        self._section_geometry = geometry
        self._section_profile_bundle = self._section_profile = None
        if self._section_distance is not None:
            self._section_distance = None
            self._update_selection()
        panel = self.section_panel
        panel.kind.blockSignals(True)
        panel.kind.setCurrentIndex(panel.kind.findData(line.kind))
        panel.kind.blockSignals(False)
        panel.index.blockSignals(True)
        if line.kind != 'segment':
            panel.index.setMaximum(self.pump.grid.nrow if line.kind == 'row' else self.pump.grid.ncol)
            panel.index.setValue(line.index + 1)
        panel.index.blockSignals(False)
        panel.index.setEnabled(line.kind != 'segment')
        panel.pick.setEnabled(line.kind == 'segment' and self._map_picking_enabled)
        panel.pick.setChecked(False)
        self.map_plot.remove_actor('section_line', render=False)
        self.map_plot.remove_actor('section_start', render=False)
        a,b = (self.pump.transform.model_to_world(*point) for point in (geometry.clipped_start,geometry.clipped_end))
        if not (self.transport is not None and self.transport.kind == 'subsidence'):   # VIS-09
            self.map_plot.add_mesh(pv.Line((*a,.2),(*b,.2)), color='#d02055', line_width=4,
                                   name='section_line', pickable=False, reset_camera=False, render=False)
            self.map_plot.add_points(np.array([[*a,.21]]), color='#d02055', point_size=10,
                                     name='section_start', pickable=False, reset_camera=False, render=False)
        self.map_plot.render()
        self._refresh_section()
        return geometry

    def _set_section_line_from_ui(self, line):
        try:
            self.set_section_line(line)
        except Exception as exc:
            self.section_panel.status.setText('Section error: ' + str(exc))

    def _section_picking_changed(self, checked):
        self._section_points = []
        if checked:
            self.section_panel.status.setText('Select the first point on the map')

    def _section_map_point(self, point):
        xy = self.pump.transform.world_to_model(float(point[0]), float(point[1]))
        self._section_points.append(xy)
        if len(self._section_points) == 1:
            self.section_panel.status.setText('Select the second point on the map')
            return
        a,b = self._section_points[:2]
        self.section_panel.pick.setChecked(False)
        self._set_section_line_from_ui(SectionLine.segment(a,b))

    def _section_cell_picked(self, k,i,j,distance):
        self.select_cell(k,i,j,section_distance=distance)

    def _section_frame_error(self, message):
        self.section_panel.canvas.set_data(None,message='No data for selected frame: '+message)
        self.section_panel.status.setText('No data for selected frame: '+message)
        if self._section_distance is not None:
            self._update_selection()

    def _refresh_section(self):
        if self.pump is None or self._section_geometry is None:
            return
        if (self.playback.active or self._guided_pmwin) and not self.section_panel.isVisible():
            self._section_dirty = True   # hidden tab: recomputed when shown
            return
        self._section_dirty = False
        panel = self.section_panel
        b = self.bundle
        if b is None or b.time_index != self.state.requested_time_index:
            panel.canvas.set_data(None,message='Waiting for saved frame / no data')
            if not panel.pick.isChecked():
                panel.status.setText('Waiting for saved frame / no data')
            if self._section_distance is not None:
                self._update_selection()
            return
        if self._section_profile_bundle is not b:
            self._section_profile = SectionService.from_frame(self.pump,self._section_geometry,b.time_index,b.heads,b.drawdown)
            self._section_profile_bundle = b
        mode = self.state.data_mode
        policy = panel.scale.currentData()
        details = {}
        if mode == 'head':
            policy = 'head'
            result = self._section_head_scale_result
            if result is None and not self._section_head_scale_pending and not self._section_head_scale_error_message:
                self._start_section_head_scale()
            limits = result.robust if result is not None else None
            ready = result is not None and limits is not None
            scope = scale_label(result,'robust') if result is not None else 'waiting for robust head scale'
            if result is not None:
                details = dict(target_layers=[k+1 for k in result.layers], percentile=result.percentile,
                               frames=result.frames, active_count=result.active_count, suspect_count=result.suspect_count)
                if limits is None:
                    scope = 'no valid active values in target layers'
        elif policy == 'manual':
            limits = self._manual_range()
            ready = b.drawdown is not None
            scope = 'manual'
        elif policy == 'legacy':
            limits = fixed_section_range(mode,None,self._drawdown_ranges)
            ready = self._drawdown_ranges is not None and b.drawdown is not None
            scope = f'legacy D, all layers/frames, p{self.state.drawdown_percentile:g} (before QC)'
            if self._drawdown_ranges is None and not self._scale_pending and self.baseline is not None:
                self._start_scale()
        else:
            result = self._section_scale_result
            if result is None and b.drawdown is not None:
                self._start_section_scale()
            ready = result is not None and b.drawdown is not None
            limits = (result.robust if policy == 'robust' else result.global_range) if result else None
            scope = scale_label(result,policy) if result else 'waiting for QC scale'
            if result:
                details = dict(target_layers=[k+1 for k in result.layers], percentile=result.percentile,
                               frames=result.frames, active_count=result.active_count, suspect_count=result.suspect_count)
                if policy == 'robust' and limits is None and result.global_range is not None:
                    limits = result.global_range
                    scope = 'no target active cells; global QC'
        panel.canvas.scale_policy = policy
        panel.canvas.scale_details = details
        if ready:
            message = ''
        elif mode == 'head':
            message = self._section_head_scale_error_message or (
                'No values for robust head scale' if self._section_head_scale_result is not None
                else 'Waiting for robust head scale')
        else:
            message = self._section_scale_error_message or 'Waiting for fixed scale'
        panel.canvas.quantity_label = _quantity_title_for(self) if getattr(self, 'transport', None) is not None else (self._data_name_ru()+', m' if mode=='drawdown' and self.baseline is not None else None)
        panel.canvas.set_data(self._section_profile,mode=mode,limits=limits,ve=self.state.ve,
                              step=self.contour_step.value(),ready=ready,message=message,
                              model_name=self._model_display_name(),time_unit=self._time_unit_ru(),scale_scope=scope)
        if not panel.pick.isChecked():
            panel.status.setText(' | '.join([self._section_geometry.line.description(),
                                f'{len(self._section_geometry.rows)} cells along the line',
                                *self._section_geometry.warnings, *self._section_geometry.features.warnings,
                                *([self._section_head_scale_error_message] if mode == 'head' and self._section_head_scale_error_message and not ready else []),
                                *([self._section_scale_error_message] if mode != 'head' and self._section_scale_error_message and not ready else [])]))

    def _section_scale_changed(self):
        self._update_scale_controls()
        self._refresh_section()

    def configure_section_scale(self, policy, percentile=99.8, layers=None):
        # Used by combined CLI exports; call before requesting drawdown mode.
        self.section_percentile = float(percentile)
        self.section_layers = layers
        self._section_scale_result = None
        self._section_scale_error_message = None
        self._section_head_scale_result = None
        self._section_head_scale_error_message = None
        self.section_panel.scale.setCurrentIndex(self.section_panel.scale.findData(policy))
        self._refresh_section()

    def _start_section_head_scale(self):
        if getattr(self, "_vtk_export_dialog", None) is not None:
            return
        if self._section_head_scale_pending or self._section_head_scale_error_message:
            return
        self._section_head_scale_pending = True
        percentile, layers = self.section_percentile, self.section_layers
        token = (self.state.generation, percentile, layers)
        task = Task(token, lambda: scan_section_head_scale(self.pump,percentile=percentile,layers=layers))
        self._section_head_scale_task = task
        task.signals.ready.connect(self._section_head_scale_ready)
        task.signals.error.connect(self._section_head_scale_error)
        (self._scale_pool if self._guided_pmwin else self.coordinator.pool).start(task)

    def _section_head_scale_ready(self, payload):
        if not self._is_current_task('_section_head_scale_task', payload[0]):
            return
        self._section_head_scale_pending = False
        self._section_head_scale_task = None
        token, result = payload
        if token == (self.state.generation, self.section_percentile, self.section_layers):
            self._section_head_scale_result = result
        self._refresh_section()

    def _section_head_scale_error(self, token, message):
        if not self._is_current_task('_section_head_scale_task', token):
            return
        self._section_head_scale_pending = False
        self._section_head_scale_task = None
        if token == (self.state.generation, self.section_percentile, self.section_layers):
            self._section_head_scale_error_message = 'Robust head scale error: ' + message
        self._refresh_section()

    def _start_section_scale(self):
        if getattr(self, "_vtk_export_dialog", None) is not None:
            return
        if self._section_scale_pending or self._section_scale_error_message or self.baseline is None:
            return
        self._section_scale_pending = True
        percentile, layers = self.section_percentile, self.section_layers
        task = Task((self.state.generation, percentile, layers),
                    lambda: scan_section_scale(self.pump,self.baseline,self.mapping,percentile=percentile,layers=layers))
        self._section_scale_task = task
        task.signals.ready.connect(self._section_scale_ready)
        task.signals.error.connect(self._section_scale_error)
        (self._scale_pool if self._guided_pmwin else self.coordinator.pool).start(task)

    def _section_scale_ready(self, payload):
        if not self._is_current_task('_section_scale_task', payload[0]):
            return
        self._section_scale_pending = False
        self._section_scale_task = None
        token, result = payload
        if token == (self.state.generation, self.section_percentile, self.section_layers):
            self._section_scale_result = result
        self._refresh_section()

    def _section_scale_error(self, token, message):
        if not self._is_current_task('_section_scale_task', token):
            return
        self._section_scale_pending = False
        self._section_scale_task = None
        if token == (self.state.generation, self.section_percentile, self.section_layers):
            self._section_scale_error_message = 'Section scale error: ' + message
        self._refresh_section()

    def export_section_png(self,path,size=None):
        canvas = self.section_panel.canvas
        if self.bundle is None or self.state.displayed_time_index != self.state.requested_time_index or canvas.profile is None:
            raise RuntimeError('No displayed saved section frame')
        return export_section(canvas,path,self.pump,self.baseline,size=size,mapping=self.mapping,
                              percentile=self.section_percentile if canvas.scale_policy == 'robust' else self.state.drawdown_percentile)

    def _open_disv(self):
        from .disv_dialog import DisvDialog
        nam, _ = QFileDialog.getOpenFileName(self, "Open DISV simulation", "", "MF6 simulation (mfsim.nam)")
        if nam:
            dialog = DisvDialog(self, project=nam)
            dialog.refresh()
            dialog.exec()

    def _open_mf6_project(self):
        from .model import open_modflow_scenario
        nam, _ = QFileDialog.getOpenFileName(self, 'Open MODFLOW 6 simulation', '', 'MF6 simulation (mfsim.nam);;Name files (*.nam)')
        if not nam:
            return
        baseline, _ = QFileDialog.getOpenFileName(self, 'Optional reference heads (Cancel for none)', str(Path(nam).parent), 'Head data (*.npz *.hds *.bin *.dat)')
        try:
            from .background import load_scenario
            result=load_scenario(self, lambda: open_modflow_scenario(nam, baseline or None))
            if result is None: return
            pump, base, mapping = result
            window = self if self.pump is None else MainWindow(pump, base, mapping)
            if window is self:
                self.set_dataset(pump, base, mapping)
            window.source_args = dict(pmwin=None, modflow=nam, baseline=baseline or None)
            window.baseline_path = baseline or None
            if window is not self:
                window.show()
                self._other_window = window
        except Exception as exc:
            QMessageBox.critical(self, 'Cannot open MF6 model', str(exc))

    def _open_project(self):
        directory = QFileDialog.getExistingDirectory(self, 'Choose PMWIN project folder')
        if directory:
            self.open_pmwin_folder(directory)

    def _update_reference_controls(self):
        base = self.baseline
        idx = self.mode_box.findData('drawdown')
        if idx >= 0:
            self.mode_box.model().item(idx).setEnabled(base is not None)
            self.mode_box.setItemText(idx, 'Drawdown vs ' + reference_short(base) if base is not None else 'Drawdown (Δh)')
        self.mode_box.setToolTip(reference_label(base))
        self._reference_tree_item.setText(0, reference_label(base))

    def _choose_drawdown_reference(self):
        if self.pump is None or self.transport is not None:
            QMessageBox.information(self, 'Drawdown reference', 'Open a flow model (Head) first.')
            return
        self.playback.interrupt()
        if self._opening_project or self._budget_loading:
            return
        if getattr(self.particle_panel, '_active', None) is not None:
            QMessageBox.information(self, 'Drawdown reference', 'Wait for the current pathline calculation to finish.')
            return
        axis = self.pump.heads.time_axis
        meta = self.pump.metadata
        choices = {'First saved state (relative change)': FIRST_SAVED_REFERENCE}
        if meta.starting_heads is not None:
            choices['Starting heads STRT (explicit; not necessarily natural)'] = '@strt'
        steady = [(i,p) for i,p in enumerate(axis.points) if p.kper in meta.steady_periods]
        if steady:
            choices['Saved state in a declared steady period…'] = '@steady'
        choices['Choose saved TOTIM…'] = '@saved'
        choices['External reference heads file…'] = '@external'
        selected, ok = QInputDialog.getItem(self, 'Drawdown reference',
            reference_label(self.baseline) + '\nChoose reference for Δh = reference head − current head:',
            list(choices), 0, False)
        if not ok:
            return
        token = choices[selected]
        if token in ('@saved','@steady'):
            candidates = steady if token == '@steady' else list(enumerate(axis.points))
            entries = {f'Frame {i+1} | TOTIM {p.totim:.17g} {axis.unit.value} | period {p.kper+1}, step {p.kstp+1}':
                       f'{token}:{i}:{p.totim!r}' for i,p in candidates}
            value, ok = QInputDialog.getItem(self, 'Saved reference state', 'Select exact saved state:', list(entries), len(entries)-1, False)
            if not ok:
                return
            token = entries[value]
        elif token == '@external':
            token, _ = QFileDialog.getOpenFileName(self, 'Select reference heads', '',
                'Head data (*.npz *.hds *.bin *.dat);;All files (*)')
            if not token:
                return
        self._set_drawdown_reference(token)

    def _set_drawdown_reference(self, token):
        if getattr(self, '_vtk_export_dialog', None) is not None:
            return  # the modal export borrows the current reference
        from .model import load_baseline, compute_bundle
        from .background import run_load_dialog
        from pump_viewer.analysis import BaselineMapping, DrawdownService
        pump = self.pump
        index = self.state.displayed_time_index
        if index is None:
            index = self.state.requested_time_index
        # Prepare before changing any live state. Failure or cancellation leaves
        # the previous reference, geometry and displayed result intact.
        def prepare():
            base = load_baseline(pump, token)
            try:
                mapping = BaselineMapping(steady_baseline_index=0)
                report = DrawdownService().validate_pair(pump, base)
                if not report.ok:
                    raise ValueError('; '.join(report.violations))
                return base, mapping, compute_bundle(pump, base, mapping, index, 0, 0)
            except BaseException:
                base.close(); raise
        try:
            result = run_load_dialog(self, prepare, lambda result: result[0].close(),
                                     title='Preparing drawdown reference')
        except Exception as exc:
            QMessageBox.warning(self, 'Cannot use reference heads', str(exc))
            return
        if result is None:
            return
        base, mapping, bundle = result
        self.timer.stop()
        self.playback.interrupt()
        self._series_request += 1
        if self._series_pending is not None:
            self._series_pending[0].cancel.set()
        self._series_pending = None
        self._series_cache.clear()
        for attr in ('_head_task','_scale_task','_section_head_scale_task','_section_scale_task'):
            task = getattr(self, attr, None)
            if task is not None:
                task.cancel.set()
            setattr(self, attr, None)
        # Join the old numerical readers at their cooperative checkpoints before
        # closing the old reference. Do not rebuild model geometry or the CBC.
        self.coordinator.quiesce()
        self._scale_pool.waitForDone()
        self._head_scale_pending = self._scale_pending = False
        self._section_head_scale_pending = self._section_scale_pending = False
        self._section_scale_result = self._section_scale_error_message = None
        self._section_profile = self._section_profile_bundle = None
        old = self.baseline
        self.baseline, self.mapping = base, mapping
        self.coordinator.bind(pump, base, mapping)
        if old is not None:
            old.close()
        self.baseline_path = str(token)
        if self.source_args is not None:
            self.source_args = dict(self.source_args, baseline=str(token))
        self._drawdown_ranges = None
        self.state = replace(self.state, generation=self.coordinator.generation,
            requested_time_index=index, displayed_time_index=None, data_mode='drawdown', drawdown_range=None)
        self.bundle = None
        self._update_reference_controls()
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentIndex(self.mode_box.findData('drawdown'))
        self.mode_box.blockSignals(False)
        self._apply_mode_defaults('drawdown')
        self._update_scale_controls()
        self._update_drawdown_range(rerender=False)
        self._set_scalar_titles()
        self._apply_frame(replace(bundle, generation=self.coordinator.generation,
                                  request_id=self.coordinator.sequence))
        if self.state.selected_cell is not None and self.observation_dock.isVisible():
            self.request_series(*self.state.selected_cell, point=getattr(self, '_obs_selected', None))

    def _open_project_with_reference(self):
        directory = QFileDialog.getExistingDirectory(self, 'Choose PMWIN project folder')
        if not directory:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Choose independent reference heads', directory,
            'Head data (*.npz *.hds *.bin *.dat);;All files (*)')
        if path:
            self.open_pmwin_folder(directory, path)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        local = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if not local:
            return
        event.acceptProposedAction()
        self.open_pmwin_folder(local[0])

    def open_pmwin_folder(self, directory, reference=FIRST_SAVED_REFERENCE, *,
                          initial_mode='head', initial_layer=0, initial_totim=None,
                          budget_zones=None, raise_errors=False):
        if self._opening_project:
            return False
        directory = Path(directory).expanduser().absolute()
        if directory.is_file():
            directory = directory.parent
        # PMWIN projects sometimes keep the calculation in a data subfolder.
        def ready(p):
            return (p/'discret.dat').is_file() and (p/'bas.dat').is_file() and any((p/n).is_file() for n in ('heads.dat','last_heads.bin'))
        if not ready(directory):
            candidates = [p for p in directory.iterdir() if p.is_dir() and ready(p)] if directory.is_dir() else []
            if len(candidates) == 1:
                directory = candidates[0]
            else:
                text = ('Select the folder containing discret.dat, bas.dat and heads.dat (or last_heads.bin). '
                        'For several model folders, choose the exact folder of the calculation.')
                if raise_errors:
                    raise ValueError(text)
                QMessageBox.warning(self, 'Choose a calculated PMWIN folder', text)
                return False
        self._opening_project = True
        window = None
        result = None
        bound = False
        try:
            from .background import load_scenario
            from .model import open_scenario
            from pump_viewer.analysis.work import checkpoint
            from pump_viewer.cli import _time_index
            self.statusBar().showMessage('Opening PMWIN model…')
            def prepare():
                checkpoint('Reading PMWIN grid and saved heads…')
                return open_scenario(directory, reference)
            result = load_scenario(self, prepare)
            if result is None:
                self.statusBar().showMessage('Model opening cancelled')
                return False
            pump, base, mapping = result
            if not 0 <= initial_layer < pump.grid.nlay:
                raise ValueError(f'Layer {initial_layer+1} outside 1..{pump.grid.nlay}')
            index = len(pump.heads.time_axis)-1 if initial_totim is None else _time_index(pump.heads.time_axis, initial_totim)
            window = self if self.pump is None else MainWindow()
            window._guided_pmwin = True
            window._budget_zones = budget_zones
            window.source_args = dict(pmwin=str(directory), modflow=None, baseline=str(reference) if reference is not None else None)
            window.baseline_path = window.source_args['baseline']
            window.collapse_button.setChecked(True)
            window.statusBar().showMessage('Preparing first saved map…')
            window.set_dataset(pump, base, mapping, initial_mode=initial_mode,
                               initial_layer=initial_layer, initial_time_index=index)
            bound = True
            window.setWindowTitle(f'{window._model_display_name()} — Pump Viewer {__display_version__}')
            screen = window.screen()
            if screen is not None:
                area = screen.availableGeometry()
                window.resize(min(1440,area.width()),min(850,area.height()))
            window.component_box.hide(); window.component_label.hide()
            window.units_box.hide(); window.units_label.hide()
            window.collapse_button.setChecked(True)
            if window is not self:
                self._opened_windows.append(window)
                window._project_owner = weakref.ref(self)
                window.show()
            return True
        except Exception as exc:
            if result is not None and not bound:
                if window is not None and window.pump is not None:
                    window.close()
                else:
                    for ds in result[:2]:
                        if ds is not None:
                            ds.close()
            LOGGER.exception('Cannot open PMWIN model')
            if raise_errors:
                raise
            QMessageBox.critical(self, 'Cannot open PMWIN model',
                f'Check that the folder contains a completed calculation and readable files.\n\n{exc}')
            return False
        finally:
            self._opening_project = False

    def _export_dialog(self, view):
        if view == 'section' and self.pump is not None:
            self._show_work_panel(self.section_dock)
        if self.bundle is None:
            QMessageBox.warning(self, 'No frame', 'No displayed frame to export')
            return
        name, _ = QFileDialog.getSaveFileName(self, 'Export PNG', f'pump_{view}.png', 'PNG (*.png)')
        if name:
            if not name.lower().endswith('.png'):
                name += '.png'
            try:
                self.export_png(name, view)
                self.statusBar().showMessage('Image saved: '+name)
            except Exception as exc:
                QMessageBox.warning(self, 'Cannot export image',
                    'Wait for the displayed frame and fixed colour scale. For a section, choose a line first.\n\n'+str(exc))

    def export_png(self, path, view='map', size=None):
        if view == 'particles':
            return export_particles(path,self.pump,self.particle_panel.results,self.state.primary_layer,size=size or (1920,1080))
        if view == 'budget':
            from .budget_panel import export_png
            panel = self.budget_panel
            scope, number = panel.scope.currentData()
            return export_png(panel.project, panel.current_key, path, scope, number, panel.kind.currentData())
        if view == 'section':
            return self.export_section_png(path, size)
        if size is None:
            size = (1920, 1080)
        if self.bundle is None:
            raise RuntimeError('cannot export without a displayed frame')
        if view == 'block' and self._guided_pmwin and (self._block_build_pending or not self.block_meshes):
            raise RuntimeError('3D geometry is not ready yet')
        if self.state.data_mode == 'head' and self._head_ranges is None:
            raise RuntimeError('per-layer head scale not available yet')
        if self.state.data_mode == 'drawdown' and self.state.drawdown_range is None:
            raise RuntimeError('drawdown scale not available yet')
        if getattr(self, '_display_clim', None) is None:
            raise RuntimeError('fixed scale not available yet')
        plot = self.map_plot if view == 'map' else self.block_plot
        if view not in ('map', 'block'):
            raise ValueError('view must be map or block')
        # PNG owns its titles/legend in QPainter. Hide scene text during capture,
        # restore it immediately afterwards (GUI remains unchanged).
        hidden = []
        for name in ('map_banner', 'map_detail', 'block_banner', 'block_detail',
                     'map_time', 'block_time', 'block_orientation', 'invalid_legend'):
            actor = plot.actors.get(name)
            if actor is not None and actor.GetVisibility():
                actor.SetVisibility(False)
                hidden.append(actor)
        # VTK positions the bar title too close to its middle tick on some
        # backends. Only for PNG, hide that title and paint exactly one clear
        # heading above the scale; keep the gradient and numeric labels in VTK.
        title = self._quantity_title()
        scalar_actor = plot.scalar_bars[title] if title in plot.scalar_bars.keys() else None
        saved_vtk_title = None
        if scalar_actor is not None:
            saved_vtk_title = scalar_actor.GetTitle()
            scalar_actor.SetTitle('')
        try:
            screenshot = np.ascontiguousarray(plot.screenshot(return_img=True, window_size=size))
        finally:
            if scalar_actor is not None and saved_vtk_title is not None:
                scalar_actor.SetTitle(saved_vtk_title)
            for actor in hidden:
                actor.SetVisibility(True)

        height, width = screenshot.shape[:2]
        fmt = QImage.Format_RGBA8888 if screenshot.shape[2] == 4 else QImage.Format_RGB888
        image = QImage(screenshot.data, width, height, screenshot.strides[0], fmt).copy()
        painter = QPainter(image)
        painter.fillRect(0, 0, width, 96, QColor(255, 255, 255, 255))
        painter.setPen(QColor('#172535'))
        font_family = self._cyr_font_family or ('DejaVu Sans' if self._cyr_font else 'Sans Serif')
        painter.setFont(QFont(font_family, 16))
        painter.drawText(22, 32, f'{self._model_display_name()} | {self._view_name_ru(view)} | {self._block_layer_label() if view == 'block' else 'L'+str(self.state.primary_layer+1)} | {self._data_name_ru()}')
        painter.setFont(QFont(font_family, 11))
        painter.drawText(
            22, 60,
            f'TOTIM {self.bundle.totim:g} {self._time_unit_ru()} | '
            + (f'VE ×{self.state.ve:g} | ' if view == 'block' else '')
            + f'range {self._formatted_range(self._block_clim if view == 'block' else self._display_clim)}'
        )
        painter.drawText(22, 80, f'Scale: {self._block_scale_scope() if view == 'block' else self._scale_scope_text()}')


        painter.fillRect(0, height - 42, width, 42, QColor(255, 255, 255, 255))
        painter.setFont(QFont(font_family, 10))
        if view == 'block':
            painter.drawText(22, height - 15,
                             f'Axes: X — east, Y — north, Z — up | VE ×{self.state.ve:g}')
        else:
            painter.drawText(22, height - 15, 'N — north | Scale in metres')
        painter.drawText(width - 370, height - 15, 'Gray: dry / inactive / missing')
        # One independent title placed safely above five legend ticks.
        painter.setFont(QFont(font_family, 17))
        painter.setPen(QColor('#172535'))
        painter.drawText(0, height - 132, width, 32, int(Qt.AlignHCenter), title)
        painter.end()
        path = Path(path)
        if not image.save(str(path), 'PNG'):
            raise OSError(f'failed to write {path}')
        metadata = {
            'model': self._model_display_name(),
            'source_files': self.pump.metadata.source_files,
            'time_index': self.bundle.time_index,
            'totim': self.bundle.totim,
            'time_unit': self._time_unit_ru(),
            'layer': self.state.primary_layer + 1,
            'data_mode': self.state.data_mode,
            'reference': reference_label(self.baseline) if self.state.data_mode == 'drawdown' else None,
            'color_range': self._block_clim if view == 'block' else self._display_clim,
            'block_scope': ('all' if self.state.all_layers else 'selected') if view == 'block' else None,
            'block_color_scale': self.block_color_scope.currentData() if view == 'block' else None,
            'vertical_exaggeration': self.state.ve,
            'view': view,
            'length_unit': self.pump.metadata.length_unit,
            'warnings': self.pump.metadata.warnings,
            'contour_interval': self.contour_step.value(),
            'invalid_cell_color': 'lightgray',
            'scale_scope': self._block_scale_scope() if view == 'block' else self._scale_scope_text(),
            'drawdown_percentile': self.state.drawdown_percentile,
            'drawdown_scale_mode': self.state.drawdown_scale_mode,
        }
        path.with_suffix(path.suffix + '.json').write_text(
            json.dumps(metadata, indent=2, ensure_ascii=False, default=str), encoding='utf-8'
        )
        return path

    # -- Observations and cell time series (Stage 2) -------------------------
    @staticmethod
    def _project_directory(pump):
        from pathlib import Path
        for f in pump.metadata.source_files or ():
            d = Path(f).parent
            if any(d.glob('*.grd')) or any(d.glob('*_observation')):
                return d
        files = pump.metadata.source_files or ()
        return Path(files[0]).parent if files else None

    def _bind_observations(self, pump):
        files = []
        directory = self._project_directory(pump)
        if directory is not None and str(pump.metadata.source_format).startswith('pmwin'):
            try:
                files = load_pmwin_observations(directory, pump.grid)
            except Exception as exc:  # never block the rest of the application
                logging.getLogger(__name__).warning('observations: %s', exc)
                files = []
        self.observation_files = files
        self._series_cache.clear()
        self._obs_selected = None
        self.observation_panel.current_point = None
        self.observation_panel.series = None
        self.observation_panel.bind(files, pump.grid.nlay)
        self.observation_panel.set_layer_filter(self.state.primary_layer)
        self._draw_observation_markers()

    def _import_measurements(self):
        if self.pump is None:
            QMessageBox.information(self, 'Open a model first', 'Open a calculated model before importing measured heads.')
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Measured heads CSV (id, layer, row, column, totim, observed)',
                                              str(self._project_directory(self.pump) or Path.home()), 'CSV (*.csv)')
        if not path:
            return
        try:
            from pump_viewer.io.observations.calibration import read_csv
            from pump_viewer.io.observations import ObservationFile, ObservationPoint
            from collections import defaultdict
            groups = defaultdict(list)
            g = self.pump.grid
            for r in read_csv(path):
                k,i,j = r.layer-1,r.row-1,r.column-1
                if not (0<=k<g.nlay and 0<=i<g.nrow and 0<=j<g.ncol):
                    raise ValueError(f'{r.id}: cell outside the model')
                if not r.id or not np.isfinite(r.totim) or not np.isfinite(r.observed):
                    raise ValueError('Each measurement must have an ID, finite TOTIM and measured head')
                groups[(r.id,k,i,j)].append(r)
            if not groups:
                raise ValueError('No measurements in CSV')
            xe=np.r_[0.,np.cumsum(g.delr)]; ye=np.r_[0.,np.cumsum(g.delc)]
            points=[]
            for n,((name,k,i,j), rows) in enumerate(groups.items()):
                rows=sorted(rows,key=lambda r:r.totim)
                if len({r.totim for r in rows})!=len(rows): raise ValueError(f'{name}: duplicate measurement time')
                x=(xe[j]+xe[j+1])/2; y=ye[-1]-(ye[i]+ye[i+1])/2
                points.append(ObservationPoint(f'csv:{n}',name,'head',k,i,j,float(x),float(y),
                    times=np.array([r.totim for r in rows]),observed=np.array([r.observed for r in rows]),source=path))
            self.measurements_path=path
            self.observation_files=[f for f in self.observation_files if not f.metadata.get('measurement_csv')]
            self.observation_files.insert(0,ObservationFile('head',path,'ok',tuple(points),Path(path).stat().st_size,len(points),metadata={'measurement_csv':True}))
            self.observation_panel.bind(self.observation_files,g.nlay)
            self._draw_observation_markers()
            self.observation_panel.layer_box.setCurrentIndex(0)
            self._show_work_panel(self.observation_dock)
            self.observation_panel.select_point(points[0].id)
        except Exception as exc:
            QMessageBox.warning(self, 'Cannot import measurements', str(exc))

    def _observation_world_xy(self, pt):
        return self.pump.transform.model_to_world(pt.x, pt.y)

    def _clear_observation_actors(self, names=('observations', 'observation_selected',
                                               'observation_labels', 'observation_labels-labels',
                                               'observation_labels-points')):
        for key in names:
            try:
                self.map_plot.remove_actor(key, render=False)
            except (KeyError, ValueError):
                pass

    def _visible_observations(self):
        if self.pump is None or not self.show_observations.isChecked():
            return []
        return [p for p in self.observation_panel.visible_points() if p.inside]

    def _draw_observation_markers(self, *_):
        """Rebuilt on layer / filter / toggle changes only, never on TOTIM."""
        self._clear_observation_actors()
        self.observation_marker_builds = getattr(self, 'observation_marker_builds', 0) + 1
        pts = self._visible_observations()
        if pts:
            xyz = np.array([[*self._observation_world_xy(p), 0.35] for p in pts], dtype=float)
            self.map_plot.add_mesh(pv.PolyData(xyz), color='#ff2bd6', point_size=9,
                                   render_points_as_spheres=True, name='observations',
                                   reset_camera=False, pickable=False)
        self._draw_observation_selection(render=False)
        self.map_plot.render()

    def _draw_observation_selection(self, render=True):
        self._clear_observation_actors(('observation_selected', 'observation_labels',
                                        'observation_labels-labels', 'observation_labels-points'))
        pt = getattr(self, '_obs_selected', None)
        if pt is not None and pt.inside and self.show_observations.isChecked():
            x, y = self._observation_world_xy(pt)
            self.map_plot.add_mesh(pv.PolyData(np.array([[x, y, 0.4]])), color='#facc15', point_size=17,
                                   render_points_as_spheres=True, name='observation_selected',
                                   reset_camera=False, pickable=False)
            self.map_plot.add_point_labels(np.array([[x, y, 0.45]]), [pt.name], font_size=13,
                                           text_color='#111827', shape_color='#facc15', shape_opacity=0.9,
                                           show_points=False, always_visible=True,
                                           name='observation_labels', reset_camera=False)
        if render:
            self.map_plot.render()

    def _observation_hit(self, x, y):
        pts = self._visible_observations()
        if not pts:
            return None
        cell = float(min(np.min(self.pump.grid.delr), np.min(self.pump.grid.delc)))
        xy = np.array([self._observation_world_xy(p) for p in pts], dtype=float)
        d = np.hypot(xy[:, 0] - x, xy[:, 1] - y)
        i = int(np.argmin(d))
        return pts[i] if d[i] <= 1.5 * cell else None

    def _observation_selected(self, pt):
        self._obs_selected = pt
        self._draw_observation_selection()
        if pt is None:
            return
        self.observation_dock.raise_()
        if pt.kind == 'head' and pt.has_observed and self.state.data_mode == 'drawdown':
            self.mode_box.setCurrentIndex(self.mode_box.findData('head'))
        if not pt.inside:
            self.observation_panel.show_message(pt.name, 'Point outside the model grid: no model values')
            return
        own = self.transport.kind if self.transport is not None else None
        if pt.kind in ('compaction', 'subsidence'):
            if own == pt.kind:
                layer = 0 if pt.kind == 'subsidence' else pt.layer
                if layer is None:
                    self.observation_panel.show_message(pt.name, 'No single model layer in the source: not plotted')
                    return
                self.select_cell(layer, pt.row, pt.column)
                self.request_series(layer, pt.row, pt.column, point=pt)
                return
            from pump_viewer.io.deformation import SIM_UNAVAILABLE
            inv = self._deformation_inventory()
            found = inv is not None and getattr(inv, pt.kind) is not None
            self.observation_panel.show_message(
                pt.name, (f'{SIM_UNAVAILABLE} in this window: open Data → {pt.kind.capitalize()}' if found
                          else f'{SIM_UNAVAILABLE} ({inv.message(pt.kind) if inv is not None else pt.kind + " results not found"}); '
                               'point coordinates only, no measurements'))
            return
        if pt.layer is None:
            self.observation_panel.show_message(pt.name, 'No single model layer in the source: not plotted')
            return
        if pt.kind not in ('head', 'drawdown'):
            self.select_cell(pt.layer, pt.row, pt.column)
            self.observation_panel.show_message(
                pt.name, f'Simulated {pt.kind} is not available yet (no {pt.kind} output read); '
                         'use Plot time series for the cell head / Δh')
            return
        self.select_cell(pt.layer, pt.row, pt.column)
        self.request_series(pt.layer, pt.row, pt.column, point=pt)

    def plot_selected_cell(self):
        if self.state.selected_cell is None:
            return
        self._obs_selected = None
        self._draw_observation_selection()
        self.observation_panel.select_point(None, emit=False)   # a cell plot is not a point plot
        if self._guided_pmwin:
            self.collapse_button.setChecked(False)
        self.observation_dock.raise_()
        self.request_series(*self.state.selected_cell)

    def _series_mode(self):
        if self.transport is not None:
            return self.transport.kind
        if self.state.data_mode == 'drawdown' and self.baseline is not None and self.mapping is not None:
            return 'drawdown'
        return 'head'

    def request_series(self, k, i, j, point=None):
        """Background read of all stored steps; the last request wins."""
        import time
        mode = self._series_mode()
        if point is not None and (self._guided_pmwin or point.has_observed):
            if point.kind == 'head': mode = 'head'
            elif point.kind == 'drawdown' and self.baseline is not None: mode = 'drawdown'
        self._series_request += 1
        req = self._series_request
        from pump_viewer.analysis.timeseries import quantity_name
        where = 'land surface' if mode == 'subsidence' else f'L{k + 1}'
        title = (f'{point.name} | {point.kind} | ' if point is not None else 'Cell ') + \
                f'{where} R{i + 1} C{j + 1} | {quantity_name(mode)}'
        if mode == 'drawdown' and self.baseline is not None:
            title += ' | ' + reference_label(self.baseline)
        key = SeriesCache.key(self.pump, k, i, j, mode, self.baseline)
        cached = self._series_cache.get(key)
        if cached is not None:
            t0 = time.perf_counter()
            self.observation_panel.show_series(cached, title, point)
            self.series_timings.append((key[2:6], time.perf_counter() - t0, True))
            self._series_pending = None
            return
        self.observation_panel.show_loading(title)
        pump, base, mapping = self.pump, self.baseline, self.mapping
        latest = lambda: self._series_request != req
        started = time.perf_counter()

        def work():
            return cell_time_series(pump, k, i, j, mode=mode, baseline=base, mapping=mapping, cancelled=latest)

        task = Task((self.state.generation, 'series', req), work)
        self._series_pending = (task, title, point, key, started)
        task.signals.ready.connect(self._series_ready)
        task.signals.error.connect(self._series_error)
        self.coordinator.pool.start(task)

    def _series_ready(self, payload):
        import time
        token, series = payload
        pending = self._series_pending
        if pending is None or token != pending[0].token or series is None:
            return  # superseded: last request wins
        _, title, point, key, started = pending
        self._series_pending = None
        self._series_cache.put(key, series)
        self.observation_panel.show_series(series, title, point)
        self.series_timings.append((key[2:6], time.perf_counter() - started, False))

    def _series_error(self, token, message):
        pending = self._series_pending
        if pending is None or token != pending[0].token:
            return
        self._series_pending = None
        self.observation_panel.show_message(pending[1], 'Error: ' + message)

    # -- Time playback (V1 stage 3) ----------------------------------------
    def _sync_budget_to_display(self):
        if self.pump is None or self._closing:
            return
        if self._budget_deferred:
            if self._opening_project or self._budget_loading or getattr(self, '_bottom_collapsed', False):
                return
            if not self._ensure_budget():
                return
        if self.bundle is None or self.budget_panel.project is None:
            return
        tp = self.pump.heads.time_axis.by_index(self.bundle.time_index)
        if self.budget_panel.current_key != (tp.kstp, tp.kper):
            self.budget_panel.sync_head((tp.kstp, tp.kper))

    def _fixed_scale_available(self):
        if self.state.data_mode == 'head':
            return self._head_ranges is not None and self._head_ranges[self.state.primary_layer] is not None
        return self.state.drawdown_range is not None

    def _fixed_playback_ready(self):
        return (not self._guided_pmwin or (self.bundle is not None and self._fixed_scale_available()
                and not self._block_build_pending))

    def _update_fixed_playback_controls(self):
        if self._guided_pmwin:
            ready = self._fixed_playback_ready()
            self.play_button.setEnabled(self.playback.can_play and ready)
            if hasattr(self, 'animation_panel'):
                self.animation_panel.play_all.setEnabled(ready)
            if not ready:
                self.play_button.setToolTip('Wait for fixed colour scale and 3D preparation; use the slider meanwhile')
            elif not self.playback.active:
                self.play_button.setToolTip('Play')

    def _toggle_fixed_playback(self):
        if self.playback.active or self._fixed_playback_ready():
            self.playback.toggle()
        else:
            self.statusBar().showMessage('Wait for the fixed colour scale before animation. The slider remains available.')

    def _set_playback_enabled(self, enabled):
        for w in (self.prev_button, self.play_button, self.stop_button, self.next_button,
                  self.speed_box, self.loop_box):
            w.setEnabled(bool(enabled))

    def _update_frame_label(self, index):
        n = len(self.pump.heads.time_axis) if self.pump is not None else 0
        self.frame_label.setText(f'Frame {index + 1} / {n}' if n else 'Frame — / —')

    def _coordinator_busy(self, busy):
        if self.playback.active:
            return            # the playback status owns the status bar while playing
        if busy:
            self.statusBar().showMessage('Reading frame…')
        else:
            self._status_ready()

    def _playback_request(self, index):
        """Controller asks for a step; label/slider change only once it is displayed."""
        if self.pump is None:
            return
        self.timer.stop()
        self.state = replace(self.state, requested_time_index=index)
        self.coordinator.request(index)

    def _playback_status(self):
        b = self.bundle
        n = len(self.pump.heads.time_axis)
        text = self.playback.state
        if b is not None:
            text += (f' | {self.playback.speed} steps/s | frame {b.time_index + 1}/{n} | '
                     f'TOTIM {b.totim:g} {self._time_unit_ru()}')
        if self._guided_pmwin and self.playback.active:
            text += ' | contours restored on pause'
        self.statusBar().showMessage(text)

    def _playback_state(self, state):
        playing = state in (PLAYING, BUFFERING)
        # pyvistaqt re-renders every interactor 5×/s on its own timer; during
        # playback each displayed step is rendered explicitly once instead.
        for plot in (self.map_plot, self.block_plot):
            timer = getattr(plot, 'render_timer', None)
            if timer is not None:
                if playing:
                    timer.stop()
                elif not timer.isActive() and not getattr(self, '_closing', False):
                    timer.start()
        self.play_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPause if playing else QStyle.SP_MediaPlay))
        self.play_button.setToolTip('Pause' if playing else 'Play')
        if state.startswith('Error'):
            self.statusBar().showMessage(state)
            return
        if state == PAUSED and self.bundle is not None:
            # Pause keeps the last fully displayed step: drop an in-flight read.
            if self.state.requested_time_index != self.bundle.time_index:
                self.coordinator.invalidate()
                self.state = replace(self.state, requested_time_index=self.bundle.time_index)
            self.particle_panel.refresh()
            if getattr(self, '_section_dirty', False):
                self._refresh_section()
            if self._guided_pmwin:
                self._draw_contours(self.bundle); self.map_plot.render()
        if state in (PLAYING, BUFFERING, PAUSED):
            self._playback_status()
        elif state == STOPPED:
            self.statusBar().showMessage('Ready')
            self._status_ready()

    def _mark_particles_stale(self):
        panel = self.particle_panel
        if panel.results and panel.enabled.isChecked():
            shown = ', '.join(f'{r.metadata["totim"]:g}' for r in panel.results)
            panel.status.setText(f'Pathlines are for TOTIM {shown} (stale during playback; '
                                 'recomputed on pause)')

    # -- MT3DMS transport (V1 stage 4) ---------------------------------------
    def _bind_transport(self):
        from pump_viewer.io.mt3dms import discover_transport, RESULTS_NOT_FOUND
        box, comp = self.mode_box, self.component_box
        comp.blockSignals(True); comp.clear()
        if self.transport is not None and self.transport.kind in ('compaction', 'subsidence'):
            comp.blockSignals(False)
            return self._bind_deformation_window()
        if self.transport is not None and self.transport.kind == 'porosity':
            comp.blockSignals(False)
            return self._bind_porosity_window()
        if self.transport is not None:
            ctx = self.transport
            box.setItemText(box.findData('head'), 'Concentration')
            self._uniform_secondary_box('concentration')
            for c in ctx.inventory.components:
                comp.addItem(c.id, c.id)
            comp.setCurrentIndex(max(0, comp.findData(ctx.component.id)))
            comp.setEnabled(len(ctx.inventory.components) > 1)
            comp.setToolTip(ctx.component.name)
            mask = ctx.component.mask
            if ctx.component.metadata.get('format') == 'mf6-gwt':
                mask_text = 'IDOMAIN > 0 (active mask)'
                self.setWindowTitle(f'Pump Viewer {__display_version__} — MF6 GWT concentration (BETA) — {ctx.component.name}')
                self.statusBar().showMessage('MF6 GWT: saved concentrations, model units; no mass budget', 15000)
            else:
                mask_text = (f'ICBUND from {Path(mask.source).name}' if mask is not None and mask.known
                             else 'transport mask unknown (no ICBUND)')
                self.setWindowTitle(f'Pump Viewer {__display_version__} — MT3DMS concentration (EXPERIMENTAL) — {ctx.component.name}')
                self.project_tree.addTopLevelItem(QTreeWidgetItem(['MT3DMS support: EXPERIMENTAL (UCN reader '
                                                                   'checked on synthetic files only)']))
                try:
                    self.statusBar().showMessage('MT3DMS concentrations: EXPERIMENTAL in 1.0 — the UCN reader is '
                                                 'verified on synthetic test files only; no real external-project UCN', 15000)
                except Exception:
                    pass
            self.project_tree.addTopLevelItem(QTreeWidgetItem([f'Transport: {ctx.component.name}']))
            self.project_tree.addTopLevelItem(QTreeWidgetItem([f'Units: {ctx.component.units}']))
            self.project_tree.addTopLevelItem(QTreeWidgetItem([f'Mask: {mask_text}']))
            self.project_tree.addTopLevelItem(QTreeWidgetItem(
                [f'Transport steps: {len(self.pump.heads.time_axis)} (own TOTIM axis)']))
            self.particle_dock.setEnabled(False)
            self.particle_dock.setToolTip('Pathlines use the flow model (Head window)')
            self.plot_series_button.setToolTip('Concentration of the selected cell over all transport steps')
        else:
            inv = None
            directory = self._project_directory(self.pump)
            if directory is not None:
                try:
                    g = self.pump.grid
                    inv = (getattr(self.pump.metadata, "gwt_inventory", None)
                           if self.pump.metadata.source_format == "mf6" else
                           discover_transport(directory, (g.nlay, g.nrow, g.ncol)))
                except Exception as exc:  # never block the flow model
                    LOGGER.warning('MT3DMS discovery failed: %s', exc)
            self.transport_inventory = inv
            box.addItem('Concentration', 'concentration')
            found = inv is not None and inv.found
            box.model().item(box.findData('concentration')).setEnabled(found)
            box.setItemData(box.findData('concentration'),
                            inv.summary() if inv is not None else ('; '.join(w for w in self.pump.metadata.warnings if w.startswith('GWT unavailable:')) or ('MF6 GWT results not found' if self.pump.metadata.source_format == 'mf6' else RESULTS_NOT_FOUND)), Qt.ToolTipRole)
            if found:
                for c in inv.components:
                    comp.addItem(c.id, c.id)
                comp.setEnabled(len(inv.components) > 1)
            else:
                comp.addItem('—', None)
                comp.setEnabled(False)
                comp.setToolTip(RESULTS_NOT_FOUND)
            self.project_tree.addTopLevelItem(QTreeWidgetItem(
                ['Transport: ' + (inv.summary() if inv is not None else ('; '.join(w for w in self.pump.metadata.warnings if w.startswith('GWT unavailable:')) or ('MF6 GWT results not found' if self.pump.metadata.source_format == 'mf6' else RESULTS_NOT_FOUND)))]))
            self._bind_deformation_flow()
        comp.blockSignals(False)

    # -- Compaction / subsidence (V1 stage 5) -----------------------------
    def _deformation_inventory(self):
        if self.transport is not None:
            fw = self.transport.flow_window
            return getattr(fw, 'deformation_inventory', None) if fw is not None else None
        return getattr(self, 'deformation_inventory', None)

    def _bind_deformation_flow(self):
        from pump_viewer.io.deformation import (discover_deformation, COMPACTION_NOT_FOUND,
                                                SUBSIDENCE_NOT_FOUND)
        inv = None
        directory = self._project_directory(self.pump)
        if directory is not None:
            try:
                g = self.pump.grid
                inv = discover_deformation(directory, (g.nlay, g.nrow, g.ncol), self.pump.metadata.length_unit)
            except Exception as exc:  # never block the flow model
                LOGGER.warning('deformation discovery failed: %s', exc)
        self.deformation_inventory = inv
        box = self.mode_box
        for kind, label, missing in (('compaction', 'Compaction', COMPACTION_NOT_FOUND),
                                     ('subsidence', 'Subsidence', SUBSIDENCE_NOT_FOUND)):
            box.addItem(label, kind)
            i = box.findData(kind)
            res = getattr(inv, kind) if inv is not None else None
            box.model().item(i).setEnabled(res is not None)
            box.setItemData(i, inv.message(kind) if inv is not None else missing, Qt.ToolTipRole)
            self.project_tree.addTopLevelItem(QTreeWidgetItem(
                [f'{kind.capitalize()}: ' + (inv.message(kind) if inv is not None else missing)]))
        md = self.pump.metadata
        box.addItem('Effective porosity', 'porosity')
        i = box.findData('porosity')
        box.model().item(i).setEnabled(md.effective_porosity is not None)
        box.setItemData(i, md.porosity_source or 'No effective-porosity file found', Qt.ToolTipRole)
        self.project_tree.addTopLevelItem(QTreeWidgetItem(
            ['Effective porosity: ' + (md.porosity_source or 'No effective-porosity file found')
             + ('' if md.effective_porosity is not None else ' — particles use Assumed default 0.25')]))
        any_found = inv is not None and (inv.compaction is not None or inv.subsidence is not None)
        self.units_box.setEnabled(bool(any_found and any(
            r is not None and r.source_units == 'm' for r in (inv.compaction, inv.subsidence))))

    def _bind_deformation_window(self):
        ctx = self.transport
        box = self.mode_box
        box.setItemText(box.findData('head'), ctx.label)
        self._uniform_secondary_box(ctx.kind)
        self.component_box.addItem('—', None)
        self.component_box.setEnabled(False)
        self.units_box.blockSignals(True)
        self.units_box.setCurrentIndex(self.units_box.findData(ctx.component.units))
        self.units_box.blockSignals(False)
        self.units_box.setEnabled(ctx.component.result.source_units == 'm')
        res = ctx.component.result
        self.setWindowTitle(f'Pump Viewer {__display_version__} — {ctx.label} — {Path(res.path).name}')
        self.project_tree.addTopLevelItem(QTreeWidgetItem([f'{ctx.kind.capitalize()}: {res.name}']))
        self.project_tree.addTopLevelItem(QTreeWidgetItem([f'Units: {ctx.component.units} (source {res.source_units})']))
        if ctx.kind == 'compaction':
            self.project_tree.addTopLevelItem(QTreeWidgetItem(
                [f'Layers with records: {", ".join("L%d" % l for l in res.layers_present) or "none"}']))
        self.project_tree.addTopLevelItem(QTreeWidgetItem([f'Saved steps: {len(res.records)} (own TOTIM axis)']))
        self.project_tree.addTopLevelItem(QTreeWidgetItem(['Sign / accumulation: as stored (not confirmed)']))
        if ctx.kind == 'subsidence':
            self.block_scope.setCurrentIndex(self.block_scope.findData(False))   # surface field only
            self.block_scope.setEnabled(False)
            self.block_scope.setToolTip('Subsidence: colour field on the model surface (top layer)')
            self.layer_box.setEnabled(False)
            self.layer_box.setToolTip('Subsidence is a land-surface field: no layer selection')
            self.section_dock.setEnabled(False)          # DEF-05: no layered section for a surface field
            self.section_dock.setWindowTitle('Vertical section — not available for subsidence '
                                             '(land-surface field; profile along the line: DEFERRED)')
            self.section_dock.hide()
        self.particle_dock.setEnabled(False)
        self.particle_dock.setToolTip('Pathlines use the flow model (Head window)')
        self.plot_series_button.setToolTip(f'{ctx.kind.capitalize()} of the selected cell over all saved steps')
        self.statusBar().showMessage('Warning | ' + res.warnings[0])

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, '_bottom_share_done', False):
            self._bottom_share_done = True
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, _weak_callback(self.fit_bottom_share))

    def fit_bottom_share(self, share=0.28):
        """Default bottom panel height: ~28 % of the window, so map + 3D keep most of the height."""
        docks = self.bottom_docks()
        if docks and not getattr(self, '_bottom_collapsed', False):
            need = self.section_needed_height() if hasattr(self, 'section_panel') else 150
            # RC-02: show the complete section by default when it costs <= 45 % of the window (1080p);
            # on small windows keep the 9.4 share and let the panel scroll / 'Fit section' on demand
            want = max(150, need if need <= self.height() * 0.45 else int(self.height() * share))
            self.resizeDocks(docks[:1], [want], Qt.Vertical)

    def about_text(self):
        from pump_viewer import __display_version__
        import platform
        try:
            from PySide6 import __version__ as pyside
        except Exception:
            pyside = '?'
        try:
            import vtk
            vtkv = vtk.vtkVersion.GetVTKVersion()
        except Exception:
            vtkv = '?'
        return (f'Pump Viewer {__display_version__}\n'
                'Post-processor for MODFLOW / PMWIN model results (does not run the solver).\n'
                f'Python {platform.python_version()} · PySide6 {pyside} · VTK {vtkv}\n'
                'MT3DMS concentrations and compaction/subsidence: EXPERIMENTAL.')

    def show_about(self):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.about(self, 'About Pump Viewer', self.about_text())

    def section_needed_height(self):
        """RC-02: bottom-dock height that shows the complete section (controls, status, canvas
        with distance axis and legend) without clipping or scrolling."""
        panel = self.section_panel
        tabs = 60                                   # dock title + tab bar of the tabified bottom docks
        return panel.minimumSizeHint().height() + tabs

    def fit_section(self):
        """RC-02 'Fit section': show the section dock and give it the height its content needs."""
        if getattr(self, '_bottom_collapsed', False) and hasattr(self, 'collapse_button'):
            self.collapse_button.setChecked(False)
        self.section_dock.show(); self.section_dock.raise_()
        self.resizeDocks([self.section_dock], [self.section_needed_height()], Qt.Vertical)
        sa = self.section_dock.widget()
        if hasattr(sa, 'ensureWidgetVisible'):
            sa.horizontalScrollBar().setValue(0); sa.verticalScrollBar().setValue(0)

    def view_area_share(self):
        """Fraction of the window height used by the map / 3D views (layout test helper)."""
        return self.splitter.height() / max(1, self.height())

    # -- 3D layers and layout (V1 stage 9.4C/D) ----------------------------------
    def fit_block(self):
        self.block_plot.reset_camera()
        self._protect_block_legend()
        self.block_plot.render()

    def _protect_block_legend(self):
        """VIS-01 / RC-01: the colour bar has its own viewport band below the 3D scene (no camera shift
        needed any more; geometry can never pass under the legend at any zoom)."""
        try:
            cam = self.block_plot.camera
            cam.SetWindowCenter(0.0, 0.0)
            cam.Zoom(0.92)            # small margin so the fitted block is not clipped (VIS-02)
        except Exception:
            pass

    def maximize_view(self, which):
        """'map' / '3d' fills the central area; None restores both (sizes kept by the splitter)."""
        m, b = self.splitter.widget(0), self.splitter.widget(1)
        for btn, name in ((self.max_map_button, 'map'), (self.max_block_button, '3d')):
            btn.blockSignals(True); btn.setChecked(which == name); btn.blockSignals(False)
        if which is None and getattr(self, '_saved_splitter', None):
            m.setVisible(True); b.setVisible(True); self.splitter.setSizes(self._saved_splitter)
        else:
            if m.isVisible() and b.isVisible():
                self._saved_splitter = self.splitter.sizes()
            m.setVisible(which != '3d'); b.setVisible(which != 'map')
        self._maximized = which
        from PySide6.QtCore import QTimer      # refit after the splitter has applied the new sizes
        if which is not None:
            QTimer.singleShot(0, self, _weak_callback(self._reset_map_camera if which == 'map' else self.fit_block))

    def bottom_docks(self):
        return [d for d in (self.section_dock, self.budget_dock, self.particle_dock, self.observation_dock,
                            getattr(self, 'animation_dock', None), getattr(self, 'layers_dock', None))
                if d is not None and self.dockWidgetArea(d) == Qt.BottomDockWidgetArea]

    def collapse_bottom(self, collapsed):
        """Bottom panel down to its tab row (the map + 3D take the height); restore on toggle."""
        self.collapse_button.blockSignals(True); self.collapse_button.setChecked(bool(collapsed))
        self.collapse_button.blockSignals(False)
        docks = self.bottom_docks()
        for d in docks:
            w = d.widget()
            if w is not None:
                w.setVisible(not collapsed)
            if collapsed:
                d.setTitleBarWidget(QWidget())        # only the tab row remains
                d.setMaximumHeight(0)
            else:
                d.setTitleBarWidget(None)
                d.setMaximumHeight(16777215)
        self._bottom_collapsed = bool(collapsed)
        if not collapsed and docks:
            self.fit_bottom_share()
            if self._guided_pmwin and self._budget_deferred and self.budget_panel.isVisible() and not self._opening_project:
                QTimer.singleShot(0, self, _weak_callback(self._sync_budget_to_display))
        self.collapse_button.setText('▸ Panels' if collapsed else '▾ Panels')
        self._bottom_collapsed = bool(collapsed)

    def set_layer_visible(self, k, on):
        n = self.pump.grid.nlay
        vis = list(self.layer_visible or [True] * n); vis[k] = bool(on)
        self.layer_visible = vis
        self._apply_layer_style(render=True)

    def set_layer_opacity(self, k, value):
        n = self.pump.grid.nlay
        op = list(self.layer_opacity or [1.0] * n); op[k] = float(value)
        self.layer_opacity = op
        self._apply_layer_style(render=True)

    def block_color_mode(self):
        return self.block_mode_box.currentData()

    def _apply_layer_style(self, render=False):
        """Per-layer visibility / opacity and the 3D colour mode on the existing actors (no rebuild)."""
        from pump_viewer.animation import style as vs
        geometry = self.block_color_mode() == 'geometry'
        for k, actor in zip(self.block_layers, self.block_actors):
            base = self.state.all_layers or k == self.state.primary_layer
            vis = self.layer_visible is None or self.layer_visible[k]
            actor.SetVisibility(base and vis)
            actor.mapper.SetScalarVisibility(not geometry)
            if geometry:
                actor.prop.color = vs.geometry_color(k)
            if self.layer_opacity is not None:
                actor.prop.opacity = self.layer_opacity[k]
        for k, _, actor in self.block_edges:
            base = self.state.all_layers or k == self.state.primary_layer
            actor.SetVisibility(base and (self.layer_visible is None or self.layer_visible[k]))
        for title in list(self.block_plot.scalar_bars.keys()):
            try:
                self.block_plot.scalar_bars[title].SetVisibility(not geometry)
            except Exception:
                pass
        if not geometry and ' | Layers:' in self.block_subtitle.text():
            self.block_subtitle.setText(self.block_subtitle.text().split(' | Layers:')[0])
        if geometry:
            sw = ' '.join(f"<span style='background:{vs.geometry_color(k)};border:1px solid #556'>&nbsp;L{k + 1}&nbsp;</span>"
                          for k in self.block_layers)
            self.block_subtitle.setTextFormat(Qt.RichText)
            base_txt = self.block_subtitle.text().split(' | Layers:')[0]
            self.block_subtitle.setText(base_txt + ' | Layers: ' + sw + ' (colour = layer number, not lithology)')
        if hasattr(self, 'layers_panel'):
            self.layers_panel.sync()
        if render:
            self.block_plot.render()

    def depth_peeling_status(self):
        try:
            return bool(self.block_plot.renderer.GetLastRenderingUsedDepthPeeling())
        except Exception:
            return False

    # -- Units contract (V1 stage 9.4A) -------------------------------------------
    def quantity_units(self):
        t = self.transport
        if t is None:
            return 'm'
        if t.kind == 'porosity':
            return 'dimensionless'
        return t.component.units

    def _sync_units_controls(self):
        units = self.quantity_units()
        self.contour_units_label.setText(f'  Contours ({units}): ')
        t = self.transport
        if t is not None and t.kind in ('compaction', 'subsidence'):
            return                                       # m / mm box is live for deformation
        if [self.units_box.itemText(n) for n in range(self.units_box.count())] != [units]:
            self.units_box.blockSignals(True)
            self.units_box.clear(); self.units_box.addItem(units, units)
            self.units_box.blockSignals(False)
        self.units_box.setEnabled(False)
        self.units_box.setToolTip(f'Units of the displayed quantity: {units}')

    # -- QC overlays (V1 stage 9.3) ------------------------------------------------
    def _time_widgets(self):
        names = ('first_button', 'prev_button', 'play_button', 'stop_button', 'next_button', 'last_button')
        ws = [getattr(self, n) for n in names if getattr(self, n, None) is not None]
        return ws + [self.speed_box, self.loop_box, self.frame_label, self.slider,
                     *[w for w in (getattr(self, 'saved_totim_label', None), getattr(self, 'time_label', None))
                       if w is not None]]

    def _qc_categories_present(self):
        return tuple(getattr(self, '_qc_present', ()))

    def _draw_qc_overlay(self, values, valid=None):
        """Explicit colours for Zero / Suspect / Missing porosity and constant-concentration
        outlines on map and 3D (never on the value scale)."""
        from pump_viewer.qc import field_validity, overlay_categories, COLORS
        for plot in (self.map_plot, self.block_plot):
            for name in [n for n in plot.actors if str(n).startswith('qc_')]:
                plot.remove_actor(name, render=False)
        self._qc_present = ()
        if self.pump is None or self.map_mesh is None:
            return
        masks = field_validity(self.pump, values)
        cats = overlay_categories(self.pump, masks)
        k = self.state.primary_layer
        present = []
        for cat in cats:
            m = np.asarray(getattr(masks, cat), bool)
            if not m.any():
                continue
            present.append(cat)
            ids = np.asarray(self.map_mesh.cell_data['source_cell_id'], dtype=np.int64)
            sel = np.flatnonzero(m[k].reshape(-1)[ids])
            outline = cat == 'constant'
            if sel.size:
                part = self.map_mesh.extract_cells(sel).extract_surface(algorithm='dataset_surface')
                part.translate((0, 0, 0.2), inplace=True)
                self.map_plot.add_mesh(part, color=COLORS[cat], style='wireframe' if outline else 'surface',
                                       line_width=3 if outline else 1, name=f'qc_map_{cat}',
                                       pickable=False, reset_camera=False, render=False, lighting=False)
            for n, (mesh, bactor) in enumerate(zip(self.block_meshes, self.block_actors)):
                if mesh.n_cells == 0 or not bactor.GetVisibility():
                    continue
                bids = np.asarray(mesh.cell_data['source_cell_id'], dtype=np.int64)
                bsel = np.flatnonzero(m.reshape(-1)[bids])
                if bsel.size:
                    part = mesh.extract_cells(bsel).extract_surface(algorithm='dataset_surface')
                    self.block_plot.add_mesh(part, color=COLORS[cat], style='wireframe' if outline else 'surface',
                                             line_width=3 if outline else 1, name=f'qc_block_{cat}_{n}',
                                             pickable=False, reset_camera=False, render=False)
        self._qc_present = tuple(present)
        if self.transport is not None and self.transport.kind == 'subsidence' and self.block_actors:
            if valid is None:
                valid = self.bundle.valid_mask if self.bundle is not None else np.isfinite(values)
            for n, (mesh, actor) in enumerate(zip(self.block_meshes, self.block_actors)):
                if mesh.n_cells == 0 or not actor.GetVisibility() or self.block_layers[n] != 0:
                    continue                                  # land surface = top of L1 only
                part = _top_faces(mesh, values, valid)
                a = self.block_plot.add_mesh(part, scalars='value', name=f'qc_surface_{n}', show_scalar_bar=False,
                                             pickable=False, reset_camera=False, render=False,
                                             nan_color=_nan_color(actor))
                a.mapper.lookup_table = actor.mapper.lookup_table
                a.mapper.scalar_range = actor.mapper.scalar_range

    # -- Unified Data mode (V1 stage 9.2, MT-01) ---------------------------------
    @property
    def flow_window(self):
        return self if self.transport is None else self.transport.flow_window

    def fields(self):
        """FieldSource contract of every quantity of this project (pump_viewer.fields)."""
        from pump_viewer.fields import describe_fields
        fw = self.flow_window
        if fw is None or fw.pump is None:
            return {}
        return describe_fields(fw.pump, fw.baseline, getattr(fw, 'transport_inventory', None),
                               getattr(fw, 'deformation_inventory', None), getattr(fw, 'baseline_path', None))

    def _uniform_secondary_box(self, own):
        """Same six Data entries, same order, in every window; own quantity keeps key 'head'."""
        from pump_viewer.fields import MODES, LABELS
        box = self.mode_box
        fields = self.fields()
        own_label = box.itemText(box.findData('head'))
        box.blockSignals(True)
        box.clear()
        for mode in MODES:
            if mode == own:
                box.addItem(own_label, 'head')
                f = fields.get(own)
                box.setItemData(box.count() - 1, f.tooltip if f else own_label, Qt.ToolTipRole)
                continue
            key = {'head': 'flow_head', 'drawdown': 'flow_drawdown'}.get(mode, mode)
            box.addItem(LABELS[mode], key)
            f = fields.get(mode)
            box.model().item(box.count() - 1).setEnabled(bool(f is not None and f.available))
            box.setItemData(box.count() - 1, (f.tooltip if f.available else f.reason) if f else '', Qt.ToolTipRole)
        box.setCurrentIndex(box.findData('head'))
        box.blockSignals(False)

    def switch_data(self, mode):
        """Show quantity `mode` (any of pump_viewer.fields.MODES) from any window.

        Linked-window mechanism: each quantity keeps its own window, layer, time step
        and scale (re-opening returns the same window). VE and cameras are carried over
        when the geometry is the same. No TOTIM of another quantity is silently mapped.
        """
        fw = self.flow_window
        if fw is None:
            return None
        f = fw.fields().get(mode)
        if f is None or not f.available:
            self.statusBar().showMessage(f'{mode.capitalize()}: ' + (f.reason if f else 'not available'))
            return None
        if mode in ('head', 'drawdown'):
            target = fw
            if fw.state.data_mode != mode:
                fw.mode_box.setCurrentIndex(fw.mode_box.findData(mode))
            fw.show(); fw.raise_(); fw.activateWindow()
        elif mode == 'concentration':
            cid = (self.transport.component.id if self.transport is not None and self.transport.kind == 'concentration'
                   else fw.component_box.currentData())
            target = fw.open_concentration(cid)
        elif mode in ('compaction', 'subsidence'):
            target = fw.open_deformation(mode)
        else:
            target = fw.open_porosity()
        if target is not None and target is not self:
            target.adopt_view(self)
        return target

    def adopt_view(self, other):
        """Carry VE and map/3D cameras over from `other` when the grids are identical."""
        from pump_viewer.fields import same_geometry
        if other is None or other.pump is None or self.pump is None or not same_geometry(self.pump, other.pump):
            return False
        if abs(self.state.ve - other.state.ve) > 1e-12:
            self.ve_spin.setValue(other.state.ve)
        self.block_plot.camera_position = other.block_plot.camera_position
        self.map_plot.camera_position = other.map_plot.camera_position
        for plot in (self.block_plot, self.map_plot):
            plot.renderer.ResetCameraClippingRange()
            plot.render()
        return True

    # -- Effective porosity (V1 stage 6): static spatial parameter ------------
    def open_porosity(self):
        if self.transport is not None:
            fw = self.transport.flow_window
            return fw.open_porosity() if fw is not None else None
        md = self.pump.metadata
        if md.effective_porosity is None:
            self.statusBar().showMessage('Effective porosity: ' + (md.porosity_source or 'No effective-porosity file found'))
            return None
        w = self._transport_windows.get('porosity')
        if w is None or getattr(w, '_closing', False):
            from pump_viewer.core import ArrayHeadSource, ModelDataset, ModelMetadata, TimeAxis, TimePoint
            raw = np.array(md.effective_porosity, dtype=float)          # copy; the source stays read-only
            axis = TimeAxis((TimePoint(0, 0, 0.0, 0.0, 0),), md.time_unit)
            pmd = ModelMetadata(
                name=f'{md.name} | effective porosity', source_format=f'{md.source_format} | effective porosity',
                length_unit=md.length_unit, time_unit=md.time_unit,
                source_files=tuple(md.source_files), warnings=(), adapter_version='pump_viewer.io.pmwin.porosity',
                hdry=None, hnoflo=None, effective_porosity=md.effective_porosity, porosity_source=md.porosity_source)
            pmd.quantity, pmd.quantity_units = 'porosity', 'dimensionless'
            ds = ModelDataset(self.pump.grid, self.pump.transform, self.pump.boundaries,
                              ArrayHeadSource(raw[None], axis), pmd)
            comp = PorosityComponent(md.porosity_source)
            w = MainWindow(ds, None, None, initial_layer=self.state.primary_layer,
                           transport=TransportContext(None, comp, self, kind='porosity'))
            w.setGeometry(self.geometry())
            self._transport_windows['porosity'] = w
        w.show(); w.raise_(); w.activateWindow()
        return w

    def _bind_porosity_window(self):
        ctx = self.transport
        box = self.mode_box
        box.setItemText(box.findData('head'), ctx.label)
        self._uniform_secondary_box('porosity')
        self.component_box.addItem('—', None)
        self.component_box.setEnabled(False)
        self.setWindowTitle(f'Pump Viewer {__display_version__} — Effective porosity')
        from pump_viewer.io.pmwin.porosity import classify_porosity
        m = classify_porosity(self.pump.metadata.effective_porosity, self.pump.boundaries.ibound)
        self.project_tree.addTopLevelItem(QTreeWidgetItem([f'Source: {ctx.component.name}']))
        self.project_tree.addTopLevelItem(QTreeWidgetItem(['Static parameter: no time axis; dimensionless']))
        self.project_tree.addTopLevelItem(QTreeWidgetItem(
            [f'Active cells: valid {int(m["valid"].sum())}, zero {int(m["zero"].sum())}, '
             f'suspect {int(m["suspect"].sum())}, missing {int(m["missing"].sum())}']))
        self.particle_dock.setEnabled(False)
        self.particle_dock.setToolTip('Pathlines use the flow model (Head window); porosity source is chosen there')
        self.plot_series_button.setEnabled(False)
        self.plot_series_button.setToolTip('Static parameter: no time series (POR-05)')
        self.plot_series_button.setVisible(False)
        for w in self._time_widgets():                  # POR-04: no TOTIM for a static parameter
            w.setVisible(False)
        self.section_panel.canvas.static = True

    def _units_chosen(self, index):
        units = self.units_box.itemData(index)
        if self.transport is not None and self.transport.kind in ('compaction', 'subsidence'):
            if units != self.transport.component.units and self.transport.flow_window is not None:
                self.transport.flow_window.open_deformation(self.transport.kind, units)
                self.units_box.blockSignals(True)
                self.units_box.setCurrentIndex(self.units_box.findData(self.transport.component.units))
                self.units_box.blockSignals(False)

    def open_deformation(self, kind, units=None):
        """Open (or raise) the compaction / subsidence window (linked-window mechanism)."""
        from pump_viewer.io.deformation import (deformation_dataset, DeformationFileError,
                                                COMPACTION_NOT_FOUND, SUBSIDENCE_NOT_FOUND)
        if self.transport is not None:
            fw = self.transport.flow_window
            return fw.open_deformation(kind, units) if fw is not None else None
        inv = getattr(self, 'deformation_inventory', None)
        res = getattr(inv, kind, None) if inv is not None else None
        if res is None:
            self.statusBar().showMessage(COMPACTION_NOT_FOUND if kind == 'compaction' else SUBSIDENCE_NOT_FOUND)
            return None
        units = units or (self.units_box.currentData() if res.source_units == 'm' else res.source_units)
        key = (kind, units)
        w = self._transport_windows.get(key)
        if w is None or getattr(w, '_closing', False):
            try:
                ds = deformation_dataset(self.pump, res, units if res.source_units == 'm' else 'm')
            except (DeformationFileError, ValueError, OSError) as exc:
                self.statusBar().showMessage(f'Error | {kind}: {exc}')
                return None
            comp = DeformationComponent(res, ds.metadata.quantity_units)
            layer = 0 if kind == 'subsidence' else self.state.primary_layer
            w = MainWindow(ds, None, None, initial_layer=layer,
                           transport=TransportContext(inv, comp, self, kind=kind))
            w.setGeometry(self.geometry())
            self._transport_windows[key] = w
        w.show(); w.raise_(); w.activateWindow()
        return w

    def _component_chosen(self, index):
        cid = self.component_box.itemData(index)
        if cid is None:
            return
        if self.transport is not None:
            if cid != self.transport.component.id and self.transport.flow_window is not None:
                self.transport.flow_window.open_concentration(cid)
        # in the flow window the selection is used when Concentration is chosen

    def open_concentration(self, component_id=None, *, totim=None):
        """Open or raise the component, optionally at an exact transport TOTIM."""
        from pump_viewer.io.mt3dms import RESULTS_NOT_FOUND, component_dataset, TransportFileError
        inv = self.transport_inventory
        if self.transport is not None:
            fw = self.transport.flow_window
            return fw.open_concentration(component_id, totim=totim) if fw is not None else None
        if inv is None or not inv.found:
            self.statusBar().showMessage(RESULTS_NOT_FOUND)
            return None
        comp = inv.components[0] if component_id is None else next(
            (c for c in inv.components if c.id == component_id), None)
        if comp is None:
            self.statusBar().showMessage(f'Unknown transport component: {component_id}')
            return None
        from pump_viewer.cli import _time_index
        w = self._transport_windows.get(comp.id)
        if w is None or getattr(w, '_closing', False):
            try:
                ds = component_dataset(self.pump, comp)
            except (TransportFileError, OSError) as exc:
                self.statusBar().showMessage(f'Error | Transport: {exc}')
                return None
            try:
                index = _time_index(ds.heads.time_axis, totim)
                w = MainWindow(ds, None, None, initial_layer=self.state.primary_layer,
                               initial_time_index=index, transport=TransportContext(inv, comp, self))
            except BaseException:
                ds.close()
                raise
            w.setGeometry(self.geometry())
            self._transport_windows[comp.id] = w
        elif totim is not None:
            w.request_frame(_time_index(w.pump.heads.time_axis, totim))
        w.show(); w.raise_(); w.activateWindow()
        return w

    def close(self):
        # a closed linked window deletes its Qt object (MT-06); closing it again is a no-op
        import shiboken6
        return super().close() if shiboken6.isValid(self) else True

    def deleteLater(self):
        import shiboken6
        if shiboken6.isValid(self):
            super().deleteLater()

    def closeEvent(self, event):
        vtk_dialog = getattr(self, '_vtk_export_dialog', None)
        if vtk_dialog is not None:
            self._vtk_quit_requested = True
            vtk_dialog.reject()
            event.ignore()  # do not close numerical readers while VTK export owns them
            return
        if self._closing:
            event.accept()
            return
        # Camera callbacks can be emitted by VTK while closing its render window.
        self._closing = True
        self._label_timer.stop()
        self._detach_render_callbacks()
        self._contour_label_cache = None
        for w in list(self._transport_windows.values()):
            if not getattr(w, '_closing', False):
                w.close()
        self.playback.shutdown()
        if hasattr(self, 'animation'):
            self.animation.shutdown()
        if hasattr(self, 'animation_panel'):
            self.animation_panel.shutdown_export()
        self.timer.stop()
        self.particle_panel._closed = True
        for attr in ('_head_task','_scale_task','_section_head_scale_task','_section_scale_task'):
            task=getattr(self,attr,None)
            if task is not None and getattr(task,'cancel',None) is not None: task.cancel.set()
        if self._series_pending is not None: self._series_pending[0].cancel.set()
        self.coordinator.shutdown()
        self._scale_pool.waitForDone()
        # Workers are joined; discard stale queued callbacks before closing data.
        for attr in ('_head_task', '_scale_task', '_section_head_scale_task', '_section_scale_task', '_series_pending'):
            setattr(self, attr, None)
        QCoreApplication.removePostedEvents(self, QEvent.Type.MetaCall)
        self.particle_panel.close_sources()
        project = getattr(self.budget_panel, 'project', None)
        if project is not None and getattr(project.cbc, 'domain_only', False):
            project.cbc.close()
        if self.pump is not None:
            self.pump.close()
        if self.baseline is not None:
            self.baseline.close()
        self.map_plot.close()
        self.block_plot.close()
        super().closeEvent(event)
        owner_ref = getattr(self, '_project_owner', None)
        if owner_ref is not None and event.isAccepted():
            owner = owner_ref()
            if owner is not None and self in owner._opened_windows:
                owner._opened_windows.remove(self)
            self.deleteLater()
        if self.transport is not None and event.isAccepted():
            # MT-06 / 9.6D stress: a closed linked window must not stay registered in its flow
            # window (it kept the whole window, its plotters and signal closures alive per cycle).
            fw = self.transport.flow_window
            reg = getattr(fw, '_transport_windows', None) if fw is not None else None
            for key in [k for k, v in (reg or {}).items() if v is self]:
                del reg[key]
            self.transport.flow_window = None
            # No controller or panel callbacks should run after teardown.
            for timer in self.findChildren(QTimer):
                timer.stop()
            for child in self.findChildren(QWidget):
                child.blockSignals(True)
            # Controllers/panels may be retained by third-party Qt/VTK wrappers.
            # Break their back references only after all shutdown work is complete.
            try:
                self.animation.changed.disconnect(self.animation_panel.sync)
            except (RuntimeError, TypeError):
                pass
            for name in ('animation', 'animation_panel', 'particle_panel', 'layers_panel'):
                panel = getattr(self, name, None)
                if panel is not None and getattr(panel, 'window', None) is self:
                    panel.window = None
            self.deleteLater()


def _top_faces(mesh, values, valid):
    """Upward-facing outer faces of a hexahedral layer, carrying the cell value (NaN if invalid)."""
    import pyvista as pv
    surf = mesh.extract_surface(algorithm='dataset_surface')
    normals = surf.compute_normals(cell_normals=True, point_normals=False, auto_orient_normals=False,
                                   consistent_normals=False, split_vertices=False).cell_data['Normals']
    top = np.flatnonzero(np.asarray(normals)[:, 2] > 0.5)
    part = surf.extract_cells(top).extract_surface(algorithm='dataset_surface')
    ids = np.asarray(part.cell_data['source_cell_id'], dtype=np.int64)
    v = np.asarray(np.ma.getdata(values), float).reshape(-1)[ids]
    ok = np.asarray(valid, bool).reshape(-1)[ids]
    part.cell_data['value'] = np.where(ok, v, np.nan)
    return part


def _nan_color(actor):
    try:
        return tuple(actor.mapper.lookup_table.GetNanColor()[:3])
    except Exception:
        return 'lightgray'


def _count_clipped(values, valid, clim, all_layers, layer):
    """Valid 3D cells whose value lies outside the (map-matched) block colour range."""
    if clim is None:
        return 0
    v = np.asarray(np.ma.getdata(values), float)
    ok = np.asarray(valid, bool) & np.isfinite(v)
    if not all_layers:
        ok = ok.copy(); ok[np.arange(ok.shape[0]) != layer] = False
    with np.errstate(invalid='ignore'):
        return int(np.count_nonzero(ok & ((v < clim[0]) | (v > clim[1]))))


class TransportContext:
    """Links a result window (concentration / compaction / subsidence) to its flow window."""
    def __init__(self, inventory, component, flow_window=None, kind='concentration'):
        self.inventory, self.component, self.flow_window = inventory, component, flow_window
        self.kind = kind
        if kind == 'concentration':
            self.label, self.short, self.invalid_text = (f'Concentration · {component.id}', 'C',
                                                         'inactive / no value')
        elif kind == 'compaction':
            self.label, self.short, self.invalid_text = 'Compaction', 'Compaction', 'missing (no record)'
        elif kind == 'porosity':
            self.label, self.short, self.invalid_text = 'Effective porosity', 'n_e', 'inactive / missing'
        else:
            self.label, self.short, self.invalid_text = ('Subsidence (land surface)', 'Subsidence',
                                                         'missing (no record)')


class PorosityComponent:
    """Display wrapper of the project effective-porosity field."""
    def __init__(self, source):
        self.id, self.name, self.units, self.mask, self.result = 'porosity', source or 'project file', 'dimensionless', None, None


class DeformationComponent:
    """Display wrapper of a DeformationResult for the linked window."""
    def __init__(self, result, units):
        self.result, self.units = result, units
        self.id, self.name, self.mask = result.kind, result.name, None


def _porosity_cell_lines(win, k, i, j):
    """VIS-08: raw value, QC category, scale inclusion and the porosity used for velocity, separately."""
    from pump_viewer.io.pmwin.porosity import classify_porosity, DEFAULT_POROSITY
    md = win.pump.metadata
    raw = float(np.asarray(md.effective_porosity)[k, i, j])
    m = classify_porosity(md.effective_porosity, win.pump.boundaries.ibound)
    src = md.porosity_source or 'project file'
    state = 'valid' if m['valid'][k, i, j] else next(
        (n for n in ('zero', 'suspect', 'missing') if m[n][k, i, j]), 'inactive')
    out = [f'Raw effective porosity: {raw:.6g}' if np.isfinite(raw) else 'Raw effective porosity: missing (NaN)',
           f'Quality: {state.capitalize()}',
           f'Included in colour scale: {"Yes" if state == "valid" else "No"}']
    if state == 'valid':
        out += [f'Used for particle velocity: {raw:.6g}', f'Velocity porosity source: {src}']
    elif state == 'inactive':
        out += ['Used for particle velocity: — (inactive cell)']
    else:
        out += [f'Used for particle velocity: {DEFAULT_POROSITY:g}', f'Velocity porosity source: Assumed default {DEFAULT_POROSITY:g}']
    out += ['Parameter type: Static', 'Units: dimensionless']
    if np.isfinite(raw):
        out.insert(0, f'n_e {raw:.3g} dimensionless')
    out.append(f'Source: Project porosity ({src})' if state == 'valid' else f'Source: {src} — {state} (raw value kept)')
    return out


def _is_static_win(win):
    t = getattr(win, 'transport', None)
    return t is not None and getattr(t, 'kind', None) == 'porosity'


def _is_deformation_win(win):
    t = getattr(win, 'transport', None)
    return t is not None and getattr(t, 'kind', None) in ('compaction', 'subsidence')


LEGEND_BAND = 0.13          # RC-01: fraction of the view height reserved for the colour bar


def _legend_band(plot):
    """Split a PyVista plotter into a data viewport (top) and a separate legend band (bottom).

    The colour bar is moved into the band renderer, so zooming/panning the data can never put
    geometry under the legend. Returns the band renderer, or None for plotters without a real
    render window (unit-test fakes)."""
    band = getattr(plot, '_pv_legend_band', None)
    if band is not None:
        return band
    try:
        import vtk
        ren_win = plot.ren_win
        main = plot.renderer
        if ren_win is None or not hasattr(main, 'SetViewport'):
            return None
        band = vtk.vtkRenderer()
        band.SetViewport(0.0, 0.0, 1.0, LEGEND_BAND)
        band.SetBackground(1.0, 1.0, 1.0)
        band.InteractiveOff()
        band.SetLayer(0)
        main.SetViewport(0.0, LEGEND_BAND, 1.0, 1.0)
        ren_win.AddRenderer(band)
        plot._pv_legend_band = band

        def _fit_band(*_):
            # keep >= 58 px for bar + title + labels in small views (720p, docked panels)
            h = max(1, ren_win.GetSize()[1])
            f = min(0.35, max(LEGEND_BAND, 58.0 / h))
            if abs(band.GetViewport()[3] - f) > 1e-3:
                band.SetViewport(0.0, 0.0, 1.0, f)
                main.SetViewport(0.0, f, 1.0, 1.0)
        plot._pv_legend_band_observer = ren_win.AddObserver('StartEvent', _fit_band)
        _fit_band()
        return band
    except Exception:
        return None


def _quantity_title_for(win):
    transport = getattr(win, 'transport', None)
    if transport is not None:
        return f'{transport.short}, {transport.component.units}'
    if win.state.data_mode == 'drawdown':
        base = getattr(win, 'baseline', None)
        short = base.metadata.geometry_provenance.get('reference_short') if base is not None else None
        return f'Δh vs {short}, m' if short else 'Δh, m'
    return 'Head, m'
