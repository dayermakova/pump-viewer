"""3D layers dock (V1 stage 9.4C): colour mode, per-layer visibility and opacity, depth peeling state."""
from __future__ import annotations
from PySide6.QtWidgets import QWidget, QGridLayout, QLabel, QCheckBox, QSlider, QPushButton
from PySide6.QtCore import Qt


class LayersPanel(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.grid = QGridLayout(self)
        self.checks, self.sliders, self.values = [], [], []
        self.peeling = QLabel('')
        self.peeling.setWordWrap(True)
        self.enable_peeling = QPushButton('Enable depth peeling')
        self.enable_peeling.setToolTip('Correct ordering of translucent layers (if the graphics backend supports it)')
        self.enable_peeling.clicked.connect(self.try_peeling)
        self.note = QLabel('Layer geometry mode: colour = layer number, not lithology.')
        self.note.setWordWrap(True)

    def build(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None and w not in (self.peeling, self.enable_peeling, self.note):
                w.deleteLater()
        self.checks, self.sliders, self.values = [], [], []
        pump = self.window.pump
        if pump is None:
            return
        self.grid.addWidget(QLabel('Layer'), 0, 0); self.grid.addWidget(QLabel('Opacity'), 0, 1)
        for k in range(pump.grid.nlay):
            cb = QCheckBox(f'L{k + 1}'); cb.setChecked(True)
            cb.setObjectName(f'layer_visible_{k + 1}')
            sl = QSlider(Qt.Horizontal); sl.setRange(5, 100); sl.setValue(100)
            sl.setObjectName(f'layer_opacity_{k + 1}')
            val = QLabel('100%')
            cb.toggled.connect(lambda on, k=k: self.window.set_layer_visible(k, on))
            sl.valueChanged.connect(lambda v, k=k, lab=val: (lab.setText(f'{v}%'),
                                                             self.window.set_layer_opacity(k, v / 100)))
            self.grid.addWidget(cb, k + 1, 0); self.grid.addWidget(sl, k + 1, 1); self.grid.addWidget(val, k + 1, 2)
            self.checks.append(cb); self.sliders.append(sl); self.values.append(val)
        r = pump.grid.nlay + 1
        self.grid.addWidget(self.enable_peeling, r, 0, 1, 3)
        self.grid.addWidget(self.peeling, r + 1, 0, 1, 3)
        self.grid.addWidget(self.note, r + 2, 0, 1, 3)
        self.grid.setColumnStretch(1, 1)
        self.sync()

    def try_peeling(self):
        p = self.window.block_plot
        try:
            p.enable_depth_peeling(number_of_peels=8, occlusion_ratio=0.0)
            p.render()
        except Exception as exc:
            self.peeling.setText(f'Depth peeling unavailable: {exc}. Fallback: default alpha blending.')
            return
        self.sync()

    def sync(self):
        used = self.window.depth_peeling_status()
        self.peeling.setText('Depth peeling: active' if used else
                             'Depth peeling: off (fallback: alpha blending)')
