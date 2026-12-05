"""DISV commands intentionally separate from structured-grid UI/export contracts."""
import argparse
import json
import sys
from pathlib import Path
from contextlib import ExitStack


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer disv')
    p.add_argument('--modflow',required=True); p.add_argument('--grb'); p.add_argument('--kind',choices=['head','drawdown','concentration'],default='head'); p.add_argument('--totim',type=float); p.add_argument('--layer',type=int,default=1)
    p.add_argument('--baseline'); p.add_argument('--baseline-time',type=float); p.add_argument('--compare'); p.add_argument('--baseline-b'); p.add_argument('--component'); p.add_argument('--zones'); p.add_argument('--observations'); p.add_argument('--obs-output'); p.add_argument('--site')
    p.add_argument('--export-map'); p.add_argument('--export-3d'); p.add_argument('--export-section'); p.add_argument('--section-line',nargs=4,type=float); p.add_argument('--probe',nargs=2,type=float); p.add_argument('--export'); p.add_argument('--gui',action='store_true')
    p.add_argument('--lod-cells',type=int,help='Maximum original cells in 3D display (default GUI: 100000; export: full)')
    a=p.parse_args(argv)
    if a.lod_cells is not None and a.lod_cells<1: p.error('--lod-cells must be positive')
    try:
        if a.gui:
            if any((a.export_map,a.export_3d,a.export_section,a.export)): raise ValueError('GUI and batch output are separate operations')
            from PySide6.QtWidgets import QApplication
            from .ui.disv_dialog import DisvDialog
            app=QApplication.instance() or QApplication([]); dialog=DisvDialog(args=a); dialog.refresh(); dialog.exec(); return 0
        from .io.modflow import disv as d
        with ExitStack() as stack:
            project=stack.enter_context(d.Project(a.modflow,a.grb)); g=project.grid
            if not 1<=a.layer<=g.shape[0]: raise ValueError('Layer outside grid')
            if a.zones and a.observations: raise ValueError('Choose zones or observations, not both')
            if a.zones or a.observations:
                if any((a.compare,a.baseline,a.export_map,a.export_3d,a.export_section,a.probe)) or a.kind!='head': raise ValueError('Zone budget and calibration have their own output options')
                if not a.export: raise ValueError('Specify --export DIRECTORY')
                if a.zones:
                    from .io.budget.zonebudget import export
                    result=d.zonebudget(project,a.zones,a.totim); export(result,a.export)
                else:
                    rows,result=d.calibration(project,a.observations,a.obs_output)
                    time=a.totim if a.totim is not None else project.head.time_axis.by_index(0).totim
                    d.export_calibration(project,rows,result,a.export,time,a.layer,a.site)
                print(json.dumps(result,indent=2,allow_nan=False)); return 0
            if a.export: raise ValueError('--export is for zone budget or calibration')
            if a.kind!='drawdown' and (a.baseline or a.baseline_b or a.baseline_time is not None): raise ValueError('Baseline is for drawdown only')
            if a.baseline_b and not a.compare: raise ValueError('--baseline-b requires comparison')
            if a.component and (a.kind!='concentration' or a.component!=project.component): raise ValueError('Unknown component or quantity')
            time=a.totim if a.totim is not None else project.source(a.kind).time_axis.by_index(0).totim
            if a.compare:
                other=stack.enter_context(d.Project(a.compare)); v=d.compare(project,other,a.kind,time,a.baseline,a.baseline_b,a.baseline_time,a.component)
            else: v=project.values(a.kind,time,a.baseline,a.baseline_time)
            units='model units (mass/volume)' if a.kind=='concentration' else 'm'; title=f'DISV {a.kind}'+(' B − A' if a.compare else '')+f' | TOTIM {time:g} {project.unit.value}'; plane=v[a.layer-1]
            meta=dict(grid='DISV',shape=list(g.shape),quantity=a.kind,units=units,totim=time,time_unit=project.unit.value,layer=a.layer,statistics_layer=d.stats(plane),statistics_all_layers=d.stats(v),convention='B - A' if a.compare else ('reference - head' if a.kind=='drawdown' else 'saved result'),component=project.component if a.kind=='concentration' else None,transport_warning=project.transport_warning,crs=g.crs,origin=list(g.origin),project=str(project.path),comparison=a.compare,baseline=a.baseline,baseline_b=a.baseline_b,baseline_time=a.baseline_time)
            if a.probe:
                i=g.locate(*a.probe); value=plane[i]; meta['probe']=dict(layer=a.layer,cell2d=i+1,x=a.probe[0],y=a.probe[1],value=None if d.np.ma.is_masked(value) else float(value))
            if a.export_map:
                fig=d.figure_map(g,plane,title+f' | layer {a.layer}',units,bool(a.compare) or a.kind=='drawdown'); d.png(fig,a.export_map); d.jsonfile(a.export_map+'.json',{**meta,'color_limits':list(fig.axes[0].collections[0].get_clim())})
            if a.export_section:
                if not a.section_line: raise ValueError('--section-line X1 Y1 X2 Y2 required')
                d.png(d.figure_section(g,v,a.section_line,title,units,bool(a.compare) or a.kind=='drawdown'),a.export_section); d.jsonfile(a.export_section+'.json',{**meta,'section_line':a.section_line,'intervals':[(x,y,i+1) for x,y,i in g.intervals(a.section_line[:2],a.section_line[2:])]})
            if a.export_3d:
                import pyvista as pv
                plot=pv.Plotter(off_screen=True,window_size=(1200,850))
                try:
                    kw=dict(cmap='viridis',scalar_bar_args={'title':units});
                    if a.compare or a.kind=='drawdown':
                        limit=float(d.np.max(d.np.abs(v.compressed()))) or 1.; kw.update(cmap='RdBu_r',clim=(-limit,limit))
                    m=d.mesh(g,v,max_cells=a.lod_cells); meta['lod']={'source_cells':int(m.field_data['pv_source_cells'][0]),'displayed_cells':int(m.field_data['pv_displayed_cells'][0])}; plot.add_mesh(m,scalars='value',show_edges=True,**kw); plot.view_isometric(); plot.show(screenshot=a.export_3d,auto_close=False,interactive=False)
                finally: plot.close()
                d.jsonfile(a.export_3d+'.json',meta)
            print(json.dumps(meta,indent=2,allow_nan=False)); return 0
    except Exception as exc:
        print(f'DISV error: {exc}',file=sys.stderr); return 2
