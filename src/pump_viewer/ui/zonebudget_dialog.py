"""Zone budget dialog with component, transfer and total tabs."""
from io import BytesIO
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,
    QPushButton,QFileDialog,QTabWidget,QTableWidget,QTableWidgetItem,QScrollArea,QAbstractItemView)
from pump_viewer.io.budget.zonebudget import calculate,export,render


class ZoneBudgetDialog(QDialog):
    def __init__(self,parent=None,*,project='',pmwin=False,zones='',grb='',time=None):
        super().__init__(parent); self.setWindowTitle('Zone Budget'); self.resize(1000,760)
        layout=QVBoxLayout(self); self.result=None
        self.format=QComboBox(); self.format.addItems(['MODFLOW','PMWIN']); self.format.setCurrentIndex(int(pmwin)); layout.addWidget(self.format)
        def entry(label,value,browse=None):
            row=QHBoxLayout(); row.addWidget(QLabel(label)); edit=QLineEdit(str(value)); row.addWidget(edit)
            if browse:
                button=QPushButton('Browse…'); row.addWidget(button)
                def choose():
                    if browse=='project' and self.format.currentText()=='PMWIN': path=QFileDialog.getExistingDirectory(self,label)
                    else: path,_=QFileDialog.getOpenFileName(self,label)
                    if path: edit.setText(path)
                button.clicked.connect(choose)
            layout.addLayout(row); return edit
        self.project=entry('Project',project,'project'); self.zones=entry('Zone array / CSV',zones,'file'); self.grb=entry('MF6 GRB (optional override)',grb,'file')
        self.time=entry('Saved CBC TOTIM', '' if time is None else time)
        run=QPushButton('Calculate / refresh'); run.clicked.connect(self.refresh); layout.addWidget(run)
        self.summary=QLabel('Choose project and zones; select a saved CBC time.'); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        tabs=QTabWidget(); layout.addWidget(tabs,1); self.tables={}
        for name in ('components','transfers','totals'):
            table=QTableWidget(); table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.tables[name]=table; tabs.addTab(table,name.title())
        self.image=QLabel(); scroll=QScrollArea(); scroll.setWidget(self.image); scroll.setWidgetResizable(True); tabs.addTab(scroll,'Chart')
        self.save=QPushButton('Export CSV + PNG + JSON'); self.save.setEnabled(False); self.save.clicked.connect(self.save_result); layout.addWidget(self.save)

    def refresh(self):
        self.result=None; self.save.setEnabled(False); self.image.clear()
        for table in self.tables.values(): table.clear(); table.setRowCount(0); table.setColumnCount(0)
        try:
            r=calculate(self.project.text(),self.zones.text(),pmwin=self.format.currentText()=='PMWIN',grb=self.grb.text().strip() or None,totim=float(self.time.text()) if self.time.text().strip() else None)
            for name,table in self.tables.items():
                rows=r[name]; fields=list(rows[0]) if rows else []
                table.setColumnCount(len(fields)); table.setHorizontalHeaderLabels(fields); table.setRowCount(len(rows))
                for i,row in enumerate(rows):
                    for j,k in enumerate(fields):
                        v=row[k]; table.setItem(i,j,QTableWidgetItem(f'{v:.8g}' if isinstance(v,float) else str(v)))
                table.resizeColumnsToContents()
            b=BytesIO(); render(r,b); pix=QPixmap(); pix.loadFromData(b.getvalue(),'PNG'); self.image.setPixmap(pix)
            self.result=r; self.save.setEnabled(True); self.summary.setText(f'TOTIM {r["totim"]} | {r["warning"]}')
        except Exception as e: self.summary.setText(f'Zone budget error: {e}')

    def save_result(self):
        if self.result is None: return
        path=QFileDialog.getExistingDirectory(self,'Export zone budget')
        if path:
            try: export(self.result,path)
            except Exception as e: self.summary.setText(f'Export error: {e}')
