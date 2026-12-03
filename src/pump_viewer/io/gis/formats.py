"""Optional GIS adapters; no dependency required for native-coordinate GeoJSON."""
from pathlib import Path
import json
import math
import numpy as np
from .contours import grid_features
from pump_viewer.analysis.work import checkpoint


def need(name):
    try:
        if name=='shapefile':
            import shapefile
            return shapefile
        if name=='pyproj':
            import pyproj
            return pyproj
        if name=='rasterio':
            import rasterio
            return rasterio
        raise ValueError('Unknown optional GIS dependency')
    except ImportError as exc:
        raise ValueError(f'Optional GIS dependency {name} missing; install pump-viewer[gis] or use native GeoJSON/PNG') from exc


def transform_geometry(geometry, fn):
    if geometry is None: raise ValueError('Null GIS geometry is unsupported')
    kind=geometry['type']
    if kind=='GeometryCollection': return dict(type=kind,geometries=[transform_geometry(g,fn) for g in geometry['geometries']])
    depth={'Point':0,'MultiPoint':1,'LineString':1,'MultiLineString':2,'Polygon':2,'MultiPolygon':3}.get(kind)
    if depth is None: raise ValueError('Unsupported geometry type '+kind)
    def walk(v,n):
        if n: return [walk(x,n-1) for x in v]
        if len(v)<2: raise ValueError('Coordinate must contain X/Y')
        x,y=map(float,v[:2]); a,b=fn(x,y)
        if not math.isfinite(a) or not math.isfinite(b): raise ValueError('Nonfinite GIS coordinate')
        return [float(a),float(b)]
    return dict(type=kind,coordinates=walk(geometry['coordinates'],depth))


def transformer(source,target):
    pyproj=need('pyproj')
    a,b=pyproj.CRS.from_user_input(source),pyproj.CRS.from_user_input(target)
    return pyproj.Transformer.from_crs(a,b,always_xy=True).transform


def native_crs(doc):
    crs=doc.get('crs')
    if isinstance(crs,dict) and crs.get('type')=='name': return crs.get('properties',{}).get('name')
    return doc.get('pv_crs')


def read_overlay(path, target_crs, *, native=False):
    path=Path(path)
    if path.suffix.lower()=='.shp':
        shp=need('shapefile')
        with shp.Reader(str(path)) as r:
            fs=[dict(type='Feature',geometry=s.shape.__geo_interface__,properties={}) for s in r.iterShapeRecords() if s.shape.shapeType!=0]
        prj=path.with_suffix('.prj'); source=prj.read_text(encoding='utf-8-sig').strip() if prj.is_file() else None
        declared=bool(source)
    elif path.suffix.lower() in ('.json','.geojson'):
        doc=json.loads(path.read_text(encoding='utf-8-sig'))
        if doc.get('type')!='FeatureCollection': raise ValueError('Overlay must be a GeoJSON FeatureCollection')
        fs=doc['features']; source=native_crs(doc); declared=bool(source)
        if source is None and doc.get('pv_coordinate_space')!='local': source='OGC:CRS84'
    else: raise ValueError('GIS overlays must be GeoJSON or Shapefile')
    from .source import crs_text
    source,target_crs=crs_text(source),crs_text(target_crs)
    if native:
        # Explicit user assertion; do not silently override an actual conflicting CRS.
        if declared and source and target_crs and source!=target_crs:
            pyproj=need('pyproj')
            if not pyproj.CRS.from_user_input(source).equals(pyproj.CRS.from_user_input(target_crs)):
                raise ValueError('Overlay CRS conflicts with model CRS; remove --overlay-native to reproject')
        fn=lambda x,y:(x,y)
    else:
        if not source or not target_crs: raise ValueError('Unknown overlay/model CRS; assign CRS or explicitly use --overlay-native for identical coordinates')
        fn=(lambda x,y:(x,y)) if source==target_crs else transformer(source,target_crs)
    return [dict(type='Feature',geometry=transform_geometry(f['geometry'],fn),properties=f.get('properties') or {}) for f in fs if f.get('geometry')]


def plot_geometry(ax,g):
    kind=g['type']; c=g.get('coordinates')
    if kind=='Point': ax.scatter([c[0]],[c[1]],s=28,c='#f59e0b',edgecolors='#111827',zorder=6)
    elif kind=='LineString':
        if len(c): ax.plot(*np.asarray(c).T,color='#263e50',linewidth=1.2,zorder=5)
    elif kind=='Polygon':
        for ring in c: plot_geometry(ax,dict(type='LineString',coordinates=ring))
    elif kind=='GeometryCollection':
        for item in g['geometries']: plot_geometry(ax,item)
    elif kind.startswith('Multi'):
        for item in c: plot_geometry(ax,dict(type=kind[5:],coordinates=item))
    else: raise ValueError('Unsupported GIS geometry '+kind)


def geojson(path,features,crs,*,wgs84=False):
    fs=list(features)
    if wgs84:
        if not crs: raise ValueError('WGS84 export requires a known model CRS')
        fn=transformer(crs,'OGC:CRS84')
        fs=[dict(f,geometry=transform_geometry(f['geometry'],fn)) for f in fs]
        doc=dict(type='FeatureCollection',features=fs,pv_coordinate_space='WGS84 longitude/latitude',pv_crs='OGC:CRS84')
    else:
        # RFC 7946 assumes WGS84. Native projected/local coordinates are explicitly
        # marked as a legacy GeoJSON extension, never presented as RFC 7946.
        doc=dict(type='FeatureCollection',features=fs,pv_coordinate_space='projected/native' if crs else 'local',pv_crs=crs)
        if crs: doc['crs']=dict(type='name',properties={'name':crs})
    Path(path).write_text(json.dumps(doc,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def shapefile(path,features,crs,kind):
    shp=need('shapefile'); path=Path(path)
    if crs:
        pyproj=need('pyproj'); wkt=pyproj.CRS.from_user_input(crs).to_wkt(version='WKT1_ESRI')
    else: wkt=None
    with shp.Writer(str(path),shapeType=shp.POLYLINE if kind=='lines' else shp.POLYGON,encoding='utf-8') as w:
        if kind=='lines':
            w.field('level','F',size=20,decimal=10); w.field('layer','N'); w.field('totim','F',size=20,decimal=8)
        else:
            w.field('cell2d','N'); w.field('row','N'); w.field('column','N'); w.field('layer','N'); w.field('value','F',size=20,decimal=10); w.field('valid','L')
        for f in features:
            p=f['properties']; c=f['geometry']['coordinates']
            if kind=='lines': w.line([c]); w.record(p['level'],p['layer'],p['totim'])
            else:
                ring=np.asarray(c[0]); r=ring-ring[0]; signed=np.sum(r[:-1,0]*r[1:,1]-r[1:,0]*r[:-1,1]); ring=ring[::-1] if signed>0 else ring
                w.poly([ring.tolist()]); w.record(p.get('cell2d'),p.get('row'),p.get('column'),p['layer'],p['value'],p['valid'])
    if wkt: path.with_suffix('.prj').write_text(wkt,encoding='utf-8')
    elif path.with_suffix('.prj').exists(): path.with_suffix('.prj').unlink()
    path.with_suffix('.cpg').write_text('UTF-8\n',encoding='ascii')


def geotiff(path,data,resolution,*,max_pixels=10_000_000):
    rio=need('rasterio')
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    if not data.metadata.get('crs'): raise ValueError('GeoTIFF requires a known projected model CRS; use native GeoJSON if unknown')
    crs=rio.crs.CRS.from_user_input(data.metadata['crs'])
    if not crs.is_projected or abs(crs.linear_units_factor[1]-1)>1e-10: raise ValueError('GeoTIFF requires projected metre coordinates')
    if not math.isfinite(resolution) or resolution<=0: raise ValueError('Raster resolution must be finite and positive')
    lo=np.min([np.min(p,axis=0) for p in data.polygons],axis=0); hi=np.max([np.max(p,axis=0) for p in data.polygons],axis=0)
    width,height=map(int,np.ceil((hi-lo)/resolution))
    if min(width,height)<=0 or width*height>max_pixels: raise ValueError('Raster exceeds 10 million pixels; increase --resolution')
    transform=from_origin(lo[0],hi[1],resolution,resolution)
    def shapes():
        for f in grid_features(data):
            if f['properties']['valid']: yield f['geometry'],f['properties']['value']
    checkpoint('Rasterizing cell values…')
    arr=rasterize(shapes(),out_shape=(height,width),transform=transform,fill=np.nan,dtype='float64',all_touched=False)
    with rio.open(path,'w',driver='GTiff',width=width,height=height,count=1,dtype='float64',crs=data.metadata['crs'],transform=transform,nodata=np.nan,compress='deflate') as f:
        f.write(arr,1); f.update_tags(quantity=data.metadata['quantity'],layer=str(data.metadata['layer']),totim=str(data.metadata['totim']),units=data.metadata['units'],sampling='cell value at raster pixel center; no contour interpolation')
    return dict(width=width,height=height,resolution=resolution,nodata='NaN',sampling='cell value at raster pixel center')
