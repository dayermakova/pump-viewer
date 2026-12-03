"""Contour map and GIS export CLI, shared with the GIS dialog."""
from pathlib import Path
import argparse
import json
import sys
from io import BytesIO
from .io.gis.source import load_map
from .io.gis.contours import line_features, grid_features, figure
from .io.gis.formats import geojson, shapefile, geotiff, read_overlay, need
from .analysis.work import checkpoint


def prepare(a):
    data=load_map(a.modflow or a.pmwin,pmwin=bool(a.pmwin),disv=a.disv,kind=a.kind,layer=a.layer,time=a.totim,baseline=a.baseline,baseline_time=a.baseline_time,component=a.component,georef=a.georef,crs=a.crs)
    checkpoint('Generating isolines…')
    lines,levels=line_features(data,step=a.step,levels=a.levels)
    overlays=[]
    for path in a.overlay: overlays.extend(read_overlay(path,data.metadata['crs'],native=a.overlay_native))
    meta=dict(data.metadata,contour_levels=levels,contour_features=len(lines),valid_cells=int(data.values.count()),total_cells=int(data.values.size),overlay_features=len(overlays),geojson_coordinates='WGS84' if a.wgs84 else 'native (legacy GeoJSON extension; local if CRS missing)')
    return data,lines,overlays,meta


def preview(a):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    data,lines,overlays,meta=prepare(a)
    fig=figure(data,lines,overlays,not a.no_labels); buf=BytesIO(); FigureCanvasAgg(fig).print_png(buf); fig.clear()
    return buf.getvalue(),meta


def export(a):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    # Preflight optional dependencies before creating files.
    if a.shapefile: need('shapefile'); need('pyproj')
    if a.geotiff: need('rasterio')
    if a.wgs84: need('pyproj')
    data,lines,overlays,meta=prepare(a); out=Path(a.export); out.mkdir(parents=True,exist_ok=True)
    if a.geotiff and a.resolution is None: raise ValueError('--geotiff requires --resolution in model metres')
    crs=data.metadata['crs']
    if a.geotiff and not crs: raise ValueError('GeoTIFF requires a known projected CRS')
    if a.wgs84 and not crs: raise ValueError('--wgs84 requires a known CRS')
    fig=figure(data,lines,overlays,not a.no_labels)
    FigureCanvasAgg(fig).print_png(out/'map.png'); fig.clear()
    geojson(out/'contours.geojson',lines,crs,wgs84=a.wgs84)
    if a.grid or a.shapefile or a.geotiff: geojson(out/'grid.geojson',grid_features(data),crs,wgs84=a.wgs84)
    if a.shapefile:
        shapefile(out/'contours.shp',lines,crs,'lines'); shapefile(out/'grid.shp',grid_features(data),crs,'grid')
    if a.geotiff: meta['raster']=geotiff(out/'values.tif',data,a.resolution)
    (out/'map.json').write_text(json.dumps(meta,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return meta


def parser(command='contours'):
    p=argparse.ArgumentParser(prog='pump-viewer '+command)
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--modflow'); g.add_argument('--pmwin')
    p.add_argument('--disv',action='store_true'); p.add_argument('--kind',choices=['head','drawdown','concentration'],default='head')
    p.add_argument('--layer',type=int,default=1); p.add_argument('--totim',type=float); p.add_argument('--component'); p.add_argument('--baseline'); p.add_argument('--baseline-time',type=float)
    p.add_argument('--georef',help='PMWIN georeference JSON'); p.add_argument('--crs',help='Explicit CRS assignment, only if not specified in model')
    g=p.add_mutually_exclusive_group(); g.add_argument('--step',type=float); g.add_argument('--levels',type=float,nargs='+')
    p.add_argument('--no-labels',action='store_true'); p.add_argument('--overlay',action='append',default=[]); p.add_argument('--overlay-native',action='store_true',help='Assert overlay coordinates already match model XY')
    p.add_argument('--grid',action='store_true',default=command=='gis-export'); p.add_argument('--wgs84',action='store_true',help='Reproject GeoJSON to RFC 7946 lon/lat (pyproj required)')
    p.add_argument('--shapefile',action='store_true'); p.add_argument('--geotiff',action='store_true'); p.add_argument('--resolution',type=float)
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--export'); g.add_argument('--gui',action='store_true')
    return p


def main(argv=None,command='contours'):
    a=parser(command).parse_args(argv)
    try:
        if a.gui:
            from PySide6.QtWidgets import QApplication
            from .ui.gis_dialog import GISDialog
            app=QApplication.instance() or QApplication([]); dialog=GISDialog(args=a); dialog.refresh(); dialog.exec(); return 0
        print(json.dumps(export(a),indent=2,allow_nan=False)); return 0
    except Exception as exc:
        print(f'GIS error: {exc}',file=sys.stderr); return 2
