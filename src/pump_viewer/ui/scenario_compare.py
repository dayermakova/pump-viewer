"""Independent comparison dialog: no VTK actors or background tasks retained."""
from io import BytesIO
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QComboBox, QPushButton, QFileDialog, QSpinBox, QScrollArea)
from pump_viewer.io.modflow.scenario_compare import compare, render_png, export


class ComparisonDialog(QDialog):
    def __init__(self, parent=None, *, scenario_a='', scenario_b='', kind='head', time=1., layer=1,
                 component='', baseline_a='', baseline_b=''):
        super().__init__(parent)
        self.setWindowTitle('MF6 scenario comparison — B minus A')
        self.resize(1050, 850)
        self.result = None
        layout = QVBoxLayout(self)
        def entry(label, value, browse=False):
            row=QHBoxLayout(); row.addWidget(QLabel(label)); edit=QLineEdit(str(value)); row.addWidget(edit)
            if browse:
                button=QPushButton('Browse…'); row.addWidget(button)
                def choose():
                    path,_=QFileDialog.getOpenFileName(self,label,edit.text())
                    if path: edit.setText(path)
                button.clicked.connect(choose)
            layout.addLayout(row); return edit
        self.a=entry('Scenario A (mfsim.nam)',scenario_a,True)
        self.b=entry('Scenario B (mfsim.nam)',scenario_b,True)
        self.kind=QComboBox(); self.kind.addItems(['head','drawdown','concentration']); self.kind.setCurrentText(kind); layout.addWidget(self.kind)
        self.time=entry('Saved TOTIM',time); self.layer=QSpinBox(); self.layer.setRange(1,100000); self.layer.setValue(layer); layout.addWidget(self.layer)
        self.component=entry('GWT component (same species and units)',component)
        self.ba=entry('Baseline A (drawdown only)',baseline_a,True); self.bb=entry('Baseline B (drawdown only)',baseline_b,True)
        button=QPushButton('Compare / refresh'); button.clicked.connect(self.refresh); layout.addWidget(button)
        self.summary=QLabel('Choose two compatible structured MF6 projects.'); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        self.image=QLabel(); self.image.setAlignment(Qt.AlignmentFlag.AlignCenter); scroll=QScrollArea(); scroll.setWidget(self.image); scroll.setWidgetResizable(True); layout.addWidget(scroll,1)
        self.save=QPushButton('Export PNG + JSON'); self.save.setEnabled(False); self.save.clicked.connect(self.save_result); layout.addWidget(self.save)

    def refresh(self):
        self.result=None; self.save.setEnabled(False); self.image.clear()
        try:
            kind=self.kind.currentText()
            result=compare(self.a.text(),self.b.text(),kind=kind,time=float(self.time.text()),layer=self.layer.value(),
                component=self.component.text() or None if kind=='concentration' else None,
                baseline_a=self.ba.text() or None if kind=='drawdown' else None,
                baseline_b=self.bb.text() or None if kind=='drawdown' else None)
            buf=BytesIO(); render_png(result,buf); pix=QPixmap(); pix.loadFromData(buf.getvalue(),'PNG'); self.image.setPixmap(pix)
            s=result.metadata['statistics_layer']; self.summary.setText('Layer (B − A): '+', '.join(f'{k}={v:.6g}' for k,v in s.items())); self.result=result; self.save.setEnabled(True)
        except Exception as exc:
            self.summary.setText(f'Comparison error: {exc}')

    def save_result(self):
        if self.result is None: return
        path,_=QFileDialog.getSaveFileName(self,'Export comparison','difference.png','PNG (*.png)')
        if path:
            try: export(self.result,path)
            except Exception as exc: self.summary.setText(f'Export error: {exc}')
