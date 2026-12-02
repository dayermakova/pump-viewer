"""MODPATH 7 read-only visualization command."""
import argparse
import json
import sys


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer modpath')
    p.add_argument('--pathline'); p.add_argument('--endpoint'); p.add_argument('--timeseries'); p.add_argument('--source',choices=['pathline','timeseries'],default='pathline')
    p.add_argument('--modflow',help='Optional MF6 DIS/DISV grid overlay'); p.add_argument('--coordinates',choices=['local','world'],default='local'); p.add_argument('--time-unit',default='model time units'); p.add_argument('--direction',choices=['forward','backward']); p.add_argument('--groups',nargs='+',type=int,default=[]); p.add_argument('--statuses',nargs='+',type=int,default=[]); p.add_argument('--well-node',type=int,help='One-based node; forward ending / backward starting cell'); p.add_argument('--isochrones',nargs='+',type=float,default=[]); p.add_argument('--export'); p.add_argument('--gui',action='store_true')
    a=p.parse_args(argv)
    try:
        if a.gui:
            if a.export: raise ValueError('Choose GUI or batch export')
            from PySide6.QtWidgets import QApplication
            from .ui.modpath_dialog import ModpathDialog
            app=QApplication.instance() or QApplication([]); dialog=ModpathDialog(args=a); dialog.refresh(); dialog.exec(); return 0
        from .io.modpath import analysis as m
        if a.timeseries and not a.pathline: a.source='timeseries'
        d=m.load(pathline=a.pathline,timeseries=a.timeseries,endpoint=a.endpoint,source=a.source,groups=a.groups,well_node=a.well_node,statuses=a.statuses,direction=a.direction)
        grid=m.model_grid(a.modflow) if a.modflow else None
        r=m.export(d,a.isochrones,a.time_unit,a.export,grid=grid,coordinates=a.coordinates) if a.export else m.report(d,a.isochrones,a.time_unit)
        print(json.dumps(r,indent=2,allow_nan=False)); return 0
    except Exception as e:
        print(f'MODPATH error: {e}',file=sys.stderr); return 2
