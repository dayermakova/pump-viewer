#!/usr/bin/env python3
"""Independent numerical assertions on the three demonstration reports."""
import argparse
import json
from pathlib import Path
import math
import re


def check(root):
    root=Path(root)
    for name,n,steps in [('twri',4,1),('transient',44,11),('disv',4,1)]:
        m=json.loads((root/(name+'.json')).read_text()); pdf=(root/(name+'.pdf')).read_bytes()
        assert pdf.startswith(b'%PDF-') and pdf.rstrip().endswith(b'%%EOF'),name
        assert len(re.findall(rb'/Type\s*/Page\b',pdf))==m['pages']==len(m['sections']),name
        assert {'overview','head','section','head_timeseries','budget_components','budget_totals','zone_totals','zone_components','zone_transfers','calibration_statistics','calibration_scatter','calibration_map','calibration_timeseries','coverage'}<=set(m['sections']),m
        assert len(m['head_series']['totim'])==steps and all(v is not None for v in m['head_series']['mean']),name
        stats=m['calibration']['statistics']; assert stats['n']==n and m['calibration']['excluded']==0,name
        for key,value in [('me',0),('mae',.2),('rmse',math.sqrt(.05))]: assert math.isclose(stats[key],value,abs_tol=1e-8),(name,stats)
        assert all(abs(t['percent_discrepancy'])<1e-4 for t in m['zonebudget']['totals'] if t['percent_discrepancy'] is not None),name
        if name=='twri': assert m['omitted']=={'drawdown':'No explicit baseline supplied'}
        else: assert not m['omitted'] and 'drawdown' in m['sections'],name
        if name=='disv':
            assert math.isclose(m['head']['minimum'],5.,abs_tol=1e-7) and math.isclose(m['head']['maximum'],11.,abs_tol=1e-7)
            assert math.isclose(m['drawdown']['minimum'],-3.,abs_tol=1e-7) and math.isclose(m['drawdown']['maximum'],0.,abs_tol=1e-7)
            assert any(r['from_zone']==1 and r['to_zone']==2 and math.isclose(r['rate'],2.,abs_tol=1e-7) for r in m['zonebudget']['transfers'])
        print(name,m['pages'],'pages',stats)
    print('PASS: 3 PDF + 3 JSON; calibration, time series, section and zone budget verified')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('work',type=Path); check(p.parse_args().work)
