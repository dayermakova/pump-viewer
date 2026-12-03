#!/usr/bin/env python3
"""Independent checks of the MVP-12 export bundle, including world XY."""
import argparse
import json
from pathlib import Path
import math
import numpy as np


def load(p): return json.loads(p.read_text(encoding='utf-8'))


def check(root):
    root=Path(root); exports=root/'exports'
    expected=['dis','disv','drawdown','plume','disv-concentration','disv-drawdown','pmwin']
    for name in expected:
        d=exports/name
        assert (d/'map.png').read_bytes().startswith(b'\x89PNG'),name
        meta=load(d/'map.json'); lines=load(d/'contours.geojson'); grid=load(d/'grid.geojson')
        assert len(lines['features'])==meta['contour_features'] and len(grid['features'])==meta['total_cells'],name
        assert sum(f['properties']['valid'] for f in grid['features'])==meta['valid_cells'],name
        assert grid['pv_crs']==meta['crs'],name
    for name in ['dis','disv']:
        d=exports/name; m=load(d/'map.json'); lines=load(d/'contours.geojson')['features']; grid=load(d/'grid.geojson')['features']
        assert m['crs']=='EPSG:3763' and np.allclose(m['origin'],[1000,2000,30]),name
        assert m['overlay_features']==3 and m['valid_cells']==8 and m['contour_levels']==[6.,7.] and len(lines)==2,name
        np.testing.assert_allclose([f['properties']['value'] for f in grid],[8,7,6,5]*2,atol=1e-7)
        for f in lines:
            xy=np.asarray(f['geometry']['coordinates'])-[1000,2000]; t=math.radians(30); local=xy@np.array([[math.cos(t),-math.sin(t)],[math.sin(t),math.cos(t)]])
            np.testing.assert_allclose(local[:,0],85-10*f['properties']['level'],atol=1e-7)
            assert abs(np.linalg.norm(np.diff(local,axis=0),axis=1).sum()-20)<1e-7
    d=exports/'drawdown'; np.testing.assert_allclose([f['properties']['value'] for f in load(d/'grid.geojson')['features']],[1,2,3,4]*2,atol=1e-7)
    assert load(d/'map.json')['contour_levels']==[2.,3.]
    d=exports/'plume'; m=load(d/'map.json'); assert m['valid_cells']==199 and m['contour_levels']==[10.,20.,30.] and m['contour_features']>=3
    cells=load(d/'grid.geojson')['features']; value=next(f['properties']['value'] for f in cells if f['properties']['row']==6 and f['properties']['column']==4)
    assert abs(value-44.508)<.01
    d=exports/'disv-concentration'; assert not load(d/'contours.geojson')['features']; np.testing.assert_allclose([f['properties']['value'] for f in load(d/'grid.geojson')['features']],7,atol=1e-7)
    d=exports/'disv-drawdown'; np.testing.assert_allclose([f['properties']['value'] for f in load(d/'grid.geojson')['features']],[-3,-2.25,-1.25,0],atol=1e-7)
    assert load(d/'map.json')['contour_levels']==[-2.,-1.]
    m=load(exports/'pmwin'/'map.json'); assert m['crs']=='EPSG:3763' and m['valid_cells']==5
    b=load(root/'pmwin-benchmark.json'); assert b['numeric_exact'] and b['all_saved_states_checked'] and b['head_checked_states']==1 and b['cbc_checked_states']==2 and b['cbc_terms_checked']==14 and b['cbc_layers_checked_per_term']==2
    d=exports/'dis'; optional=(d/'values.tif').is_file()
    if optional:
        import rasterio,shapefile
        with rasterio.open(d/'values.tif') as r:
            assert r.crs.to_epsg()==3763 and np.isnan(r.nodata)
            for i,h in enumerate([8,7,6,5]):
                x,y=10*i+5,5.; t=math.radians(30); pt=(1000+x*math.cos(t)-y*math.sin(t),2000+x*math.sin(t)+y*math.cos(t))
                assert abs(float(next(r.sample([pt]))[0])-h)<1e-7
        for name,count in [('grid',8),('contours',2)]:
            with shapefile.Reader(str(d/(name+'.shp'))) as reader: assert len(reader)==count
            assert all((d/(name+ext)).is_file() for ext in ('.shp','.shx','.dbf','.prj','.cpg'))
    print('PASS: 7 PNG + 7 JSON + 14 GeoJSON; DIS/DISV levels 6/7 at X=25/15 m, length 20 m; PMWIN exact; GWT/drawdown correct'+('; Shapefile/GeoTIFF verified' if optional else '; optional GIS formats not run'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('work',type=Path); check(p.parse_args().work)
