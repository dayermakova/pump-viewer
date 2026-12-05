"""Offscreen Qt integration: one frame, all-layer section, cell pick and PNG."""
import json
import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.analysis import BaselineMapping, SectionLine
from pump_viewer.ui.main_window import MainWindow


@pytest.fixture
def scenario():
    grid=StructuredGrid(2,2,3,np.array([10.,20.,30.]),np.array([5.,15.]),
        np.full((2,3),100.),np.stack([np.full((2,3),80.),np.full((2,3),50.)]))
    tr=GridTransform(grid); bounds=BoundaryConditions(np.ones(grid.shape,int))
    time=TimeAxis((TimePoint(0,0,1.,1.,0),TimePoint(1,0,4.,4.,1)),TimeUnit.DAYS)
    values=np.arange(12,dtype=float).reshape(grid.shape)+60
    data=np.stack([values,values+1]); data[1,0,1,0]=-1e30
    metadata=ModelMetadata('Тест','synthetic','m',TimeUnit.DAYS,hdry=-1e30,hnoflo=-999.99)
    pump=ModelDataset(grid,tr,bounds,ArrayHeadSource(data,time),metadata)
    base=ModelDataset(grid,tr,bounds,ArrayHeadSource((values+3)[None],TimeAxis((TimePoint(0,0,0.,0.,0),),TimeUnit.DAYS)),metadata)
    return pump,base


def test_section_window_time_line_pick_and_export(qtbot,scenario,tmp_path):
    pump,base=scenario
    win=MainWindow(pump,base,BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win); win.show()
    try:
        panel=win.section_panel; canvas=panel.canvas
        # Binding the dataset intentionally creates a default Row 1 section.
        qtbot.waitUntil(lambda: canvas.ready and canvas.profile is not None and win._drawdown_ranges is not None,timeout=20000)
        assert canvas.profile.geometry.line == SectionLine.row(0)
        assert win.section_dock.isVisible()
        assert 'section_line' in win.map_plot.actors
        assert canvas.profile.geometry.line==SectionLine.row(0)
        panel.kind.setCurrentIndex(panel.kind.findData('column'))
        panel.index.setValue(2)
        geom=canvas.profile.geometry
        assert geom.line==SectionLine.column(1)
        np.testing.assert_array_equal(geom.rows,[0,1])
        np.testing.assert_array_equal(geom.columns,[1,1])
        before=geom.top.copy()
        win.mode_box.setCurrentIndex(win.mode_box.findData('drawdown'))
        qtbot.waitUntil(lambda: canvas.mode=='drawdown' and canvas.ready,timeout=20000)
        assert canvas.limits==(2.,3.) and canvas.scale_policy=='robust'
        assert not canvas.cell_grid
        panel.cell_grid.setChecked(True); assert canvas.cell_grid
        panel.cell_grid.setChecked(False)
        panel.scale.setCurrentIndex(panel.scale.findData('global'))
        assert canvas.limits==(2.,3.) and canvas.scale_policy=='global'
        panel.scale.setCurrentIndex(panel.scale.findData('robust'))
        win.slider.setValue(1)
        # While the new frame is pending, never relabel the old frame.
        assert canvas.profile is None
        with pytest.raises(RuntimeError): win.export_png(tmp_path/'pending.png','section')
        qtbot.waitUntil(lambda: canvas.profile is not None and canvas.profile.totim==4 and canvas.ready,timeout=20000)
        assert canvas.profile.geometry is geom
        np.testing.assert_array_equal(canvas.profile.geometry.top,before)
        np.testing.assert_array_equal(canvas.profile.drawdown,[[2,2],[2,2]])
        win.ve_spin.setValue(3.)
        assert canvas.ve==3 and canvas.profile.geometry is geom
        panel.fill.setChecked(False); panel.labels.setChecked(True)
        assert not canvas.fill and canvas.contours
        qtbot.waitUntil(lambda: canvas._projection is not None,timeout=5000)
        x0,y0,s0,z1,sx,sy,factor,offset=canvas._projection
        distance=float(geom.distance[0]); z=90.
        click=QPoint(round(offset+factor*(x0+(distance-s0)*sx)),round(factor*(y0+(z1-z)*sy)))
        qtbot.mouseClick(canvas,Qt.LeftButton,pos=click)
        assert win.state.selected_cell==(0,0,1)
        assert 'Distance along section' in win.selection_label.text()
        assert 'TOTIM 4' in win.selection_label.text() and 'Δh 2' in win.selection_label.text()
        path=win.export_png(tmp_path/'section.png','section',size=(960,540))
        assert path.stat().st_size>100
        info=json.loads(path.with_suffix('.png.json').read_text(encoding='utf-8'))
        assert info['line']['index_1based']==2 and info['nlay']==2 and info['totim']==4
        assert info['vertical_exaggeration']==3 and info['color_range']==[2,3]
        # Map-click callback is also the route for arbitrary segment creation.
        panel.kind.setCurrentIndex(panel.kind.findData('segment'))
        if win._map_picking_enabled:
            panel.pick.setChecked(True)
            win._map_point_picked((1.,1.,0.)); win._map_point_picked((59.,19.,0.))
        else:
            win.set_section_line(SectionLine.segment((1.,1.),(59.,19.)))
        assert canvas.profile.geometry.line.kind=='segment'
        assert 'section_line' in win.map_plot.actors
    finally:
        win.close()


def test_section_without_baseline(qtbot,scenario):
    pump,base=scenario
    win=MainWindow(pump); qtbot.addWidget(win); win.show()
    try:
        canvas=win.section_panel.canvas
        # A default Row 1 head section is available even without a baseline.
        qtbot.waitUntil(lambda: canvas.ready and canvas.profile is not None,timeout=20000)
        assert canvas.profile.geometry.line == SectionLine.row(0)
        assert canvas.limits is not None
        assert not win.section_panel.scale.isEnabled()
        win.slider.setValue(1)
        assert not canvas.ready and canvas.profile is None
        qtbot.waitUntil(lambda: canvas.ready,timeout=20000)
        assert canvas.profile.totim==4
        assert not win.mode_box.model().item(1).isEnabled()
        assert win.section_panel.canvas.profile.drawdown is None
        assert win.section_panel.canvas.mode=='head'
    finally:
        win.close(); base.close()


def test_canvas_ready_invariant(qtbot):
    from pump_viewer.ui.section_view import SectionCanvas
    canvas=SectionCanvas(); qtbot.addWidget(canvas)
    canvas.set_data(None,message='ожидание')
    assert not canvas.ready and canvas.profile is None
    canvas.set_data(None,ready=True)
    assert not canvas.ready


def test_section_png_no_cell_grid_and_adaptive_layout(qtbot,scenario,tmp_path):
    from PySide6.QtGui import QImage, QPainter
    from pump_viewer.ui.section_view import SectionCanvas
    from pump_viewer.analysis import SectionService
    pump,base=scenario
    try:
        profile=SectionService().calculate(pump,SectionLine.row(0),0,base,BaselineMapping(steady_baseline_index=0))
        canvas=SectionCanvas(); qtbot.addWidget(canvas)
        canvas.set_data(profile,mode='drawdown',limits=(0.,8.),ve=0.3,ready=True)
        width,height=canvas.natural_export_size()
        assert width==1920 and height<1080
        image=QImage(width,height,QImage.Format_RGB32)
        painter=QPainter(image)
        try:
            x0,y0,s0,z1,sx,sy,factor,offset=canvas.draw(painter,width,height)
        finally:
            painter.end()
        edge=round(offset+factor*(x0+(10-s0)*sx))
        y=round(factor*(y0+(z1-90)*sy))
        assert image.pixelColor(edge-3,y)==image.pixelColor(edge,y)==image.pixelColor(edge+3,y)
        canvas.save_png(tmp_path/'compact.png')
        assert QImage(str(tmp_path/'compact.png')).height()==height
    finally:
        pump.close(); base.close()
