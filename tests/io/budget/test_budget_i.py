from pathlib import Path
import csv
import math
import importlib.util
import json
import os
import struct
import subprocess
import sys
import numpy as np
import pytest
from pump_viewer.io.budget import (BudgetFormatError,BudgetProject,CellByCellBudgetSource,ListingBudgetReader,ZoneBudgetService,read_zones,period_times,FACE_TERMS)
from pump_viewer.cli import main

ROOT=Path(__file__).resolve().parents[3]

@pytest.fixture
def fixture(tmp_path):
    spec=importlib.util.spec_from_file_location('make_i_fixture',ROOT/'build/make_ci_fixture.py')
    m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.make_fixture(tmp_path)[0]


def test_listing_and_missing_cbc(fixture):
    (fixture/'budget.dat').unlink()
    p=BudgetProject(fixture,shape=(2,2,3),times={(0,0):6,(1,0):12},time_unit='days')
    assert p.cbc is None and p.service is None and not p.errors
    assert p.keys==((0,0),(1,0))
    r=p.record((1,0)); assert r.totim==12 and r.rate_totals==(10,10,0,0)
    assert r.volume_totals==(120,120,0,0)
    assert {t.name for t in r.rates}=={'STORAGE','CONSTANT HEAD','DRAINS','RECHARGE'}
    with pytest.raises(ValueError): p.record((1,0),'layer',0)
    with pytest.raises(ValueError): p.record((2,0))
    # Existing head loading still succeeds without CBC.
    from pump_viewer.io.pmwin import PmwinAdapter
    d=PmwinAdapter(fixture).load(); d.close()


def test_full_offsets_scope_and_volume(fixture):
    times,deltas=period_times([(12,2,1)])
    p=BudgetProject(fixture,shape=(2,2,3),times=times,deltas=deltas)
    c=p.cbc
    assert c.arrays_read==0 and len(c.records)==14 and not c.compact
    assert c.records[1].offset-c.records[0].offset==36+2*2*3*4
    assert c.totim(1)==12 and len(c.get_terms(1))==7
    assert c.read_term(1,'DRAINS').sum()==-10 and c.arrays_read==1
    assert c.face_flows(1)[2][0,0,1]==4 and c.arrays_read==4
    r=p.record((1,0),'layer',0,cumulative=True)
    assert r.rate_totals==(10,10,0,0) and r.volume_totals==(120,120,0,0)
    r=p.record((1,0),'layer',1)
    assert r.rate_totals==(4,4,0,0)
    assert {t.name:t.outflow for t in p.record((1,0),'layer',0).rates}['FLOW LOWER FACE']==4
    zones=np.zeros(c.shape,dtype=int); zones[0]=1; zones[1]=2
    z=ZoneBudgetService(c,zones,deltas=deltas)
    assert z.record(1,'zone',2).rate_totals==(4,4,0,0)
    assert z.record(1,'domain').rate_totals==(10,10,0,0)
    assert z.record(1,'zone',1,period=True).volume_totals==(120,120,0,0)


def test_listing_nonzero_discrepancy_and_corruption(fixture):
    path=fixture/'output.dat'; text=path.read_text().replace('PERCENT DISCREPANCY = 0.00     PERCENT DISCREPANCY = 0.00','PERCENT DISCREPANCY = -0.03     PERCENT DISCREPANCY = -0.04')
    path.write_text(text); r=ListingBudgetReader(path).records[-1]
    assert r.rate_totals[-1]==-.04 and r.volume_totals[-1]==-.03
    path.write_text(text.replace('TOTAL OUT =','BAD ='))
    with pytest.raises(BudgetFormatError): ListingBudgetReader(path)
    c=fixture/'budget.dat'; c.write_bytes(c.read_bytes()[:-1]); p=BudgetProject(fixture,shape=(2,2,3)); assert p.cbc is None and any('CBC:' in e for e in p.errors)


def test_compact_list_preserves_gross(tmp_path):
    p=tmp_path/'compact.cbc'
    with p.open('wb') as f:
        f.write(struct.pack('>ii16siiiiddd',1,1,b'WELLS           ',2,1,-1,5,2.,2.,2.))
        f.write(struct.pack('>i16si',2,b'CONCENTRATION   ',3))
        for node,q in [(1,10.),(1,-3.),(2,-7.)]: f.write(struct.pack('>idd',node,q,0.))
    c=CellByCellBudgetSource(p,(1,1,2)); assert c.dtype.itemsize==8 and c.compact and c.totim(0)==2
    assert c.arrays_read==0 and c.read_term(0,'WELLS').tolist()==[[[7.,-7.]]]
    r=ZoneBudgetService(c).record(0,cumulative=True)
    assert r.rate_totals==(10,10,0,0) and r.volume_totals==(20,20,0,0)


def test_zone_formats(tmp_path):
    p=tmp_path/'zone'; p.write_text('2 2 3\nCONSTANT 1\nINTERNAL (3I4)\n   0   2   2\n   0   2   2\n')
    z=read_zones(p,(2,2,3)); assert np.all(z[0]==1) and z[1,0,1]==2
    p.write_text('1 1 1 1 1 1\n0 2 2 0 2 2\n'); assert np.array_equal(z,read_zones(p,(2,2,3)))
    p.write_text('1 2');
    with pytest.raises(BudgetFormatError):read_zones(p,(2,2,3))


def test_nam_unit_50_and_cli(fixture,tmp_path):
    (fixture/'budget.dat').rename(fixture/'arbitrary.bin')
    (fixture/'model.nam').write_text('LIST 6 output.dat\nDATA(BINARY) 50 arbitrary.bin\n')
    # Listing-only and CBC exports must not require saved heads or Qt.
    (fixture/'last_heads.bin').unlink()
    # Run a fresh interpreter, not only main() after test collection has
    # imported analysis/budget modules. The CLI must be import-order safe.
    out=tmp_path/'test.csv'
    env=dict(os.environ, PYTHONPATH=str(ROOT/'src'))
    result=subprocess.run([sys.executable,'-B','-m','pump_viewer','--pmwin',str(fixture),
                           '--totim','12','--budget-layer','1','--export-budget-csv',str(out)],
                          env=env,capture_output=True,text=True,timeout=60)
    assert result.returncode==0, result.stdout+'\n'+result.stderr
    meta=json.loads(Path(str(out)+'.json').read_text()); assert meta['totals']['inflow']==10 and meta['totals']['outflow']==10 and meta['layer']==1 and meta['cbc'].endswith('arbitrary.bin')
    assert main(['--pmwin',str(fixture),'--totim','9','--export-budget-csv',str(out)])==2








def test_compact_dense_and_layer_arrays(tmp_path):
    path=tmp_path/'compact.cbc'
    shape=(2,1,2)
    with path.open('wb') as f:
        for name,method,data in [
            ('RECHARGE',3,struct.pack('<2i2f',1,2,3.,4.)),
            ('EVAPOTRANSPIRAT',4,struct.pack('<2f',-1.,-2.)),
            ('FLOW LOWER FACE',1,struct.pack('<4f',1.,2.,0.,0.)),
            ('WELLS',2,struct.pack('<iifif',2,1,3.,4,-5.))]:
            f.write(struct.pack('<ii16siiiifff',1,1,name.encode().ljust(16),2,1,-2,method,1.,1.,1.)); f.write(data)
    c=CellByCellBudgetSource(path,shape)
    assert c.arrays_read==0
    assert c.read_term(0,'RECHARGE').tolist()==[[[3.,0.]],[[0.,4.]]]
    assert c.read_term(0,'EVAPOTRANSPIRAT').tolist()==[[[-1.,-2.]],[[0.,0.]]]
    assert c.read_term(0,'WELLS').tolist()==[[[3.,0.]],[[0.,-5.]]]
    assert next(t for t in ZoneBudgetService(c).record(0,'layer',0).rates if t.name=='FLOW LOWER FACE').outflow==3


def test_pmwin_zone_control_and_missing_step(tmp_path):
    p=tmp_path/'zones.dat'; p.write_text('2 1 2\n'+f'{1:10d}{1:10d}{"(2I3)":<20}{-1:10d} L1\n'+f'{1:3d}{2:3d}\nConstant 0 L2\n')
    assert read_zones(p,(2,1,2)).tolist()==[[[1,2]],[[0,0]]]
    cbc=tmp_path/'budget.dat'
    with cbc.open('wb') as f:
        for step in (1,3):
            f.write(struct.pack('<ii16siii',step,1,b'RECHARGE        ',1,1,1));f.write(struct.pack('<f',2.))
    c=CellByCellBudgetSource(cbc,(1,1,1),times={(0,0):1,(2,0):3})
    svc=ZoneBudgetService(c,deltas={(i,0):1 for i in range(3)})
    assert svc.record(1,cumulative=True).volumes is None
    assert svc.record(1).rates[0].inflow==2




def test_listing_fixed_width_180_and_listing_only_cli(fixture,tmp_path):
    # Actual MODFLOW I3 field: STEP 99 -> STEP100. TIME SUMMARY uses
    # the same spacing; total time in the fourth (DAYS) column.
    path=fixture/'output.dat'
    blocks=[]
    for day in range(1,181):
        blocks.append(f""" VOLUMETRIC BUDGET FOR ENTIRE MODEL AT END OF TIME STEP{day:3d} IN STRESS PERIOD{1:3d}
 CUMULATIVE VOLUMES L**3                RATES FOR THIS TIME STEP L**3/T
 IN:                                     IN:
 STORAGE = {day*(day+1)//2}.0000                STORAGE = {day}.0000
 TOTAL IN = {day*(day+1)//2}.0000               TOTAL IN = {day}.0000
 OUT:                                    OUT:
 STORAGE = {day*(day+1)//2}.0000                STORAGE = {day}.0000
 TOTAL OUT = {day*(day+1)//2}.0000              TOTAL OUT = {day}.0000
 IN - OUT = 0.0000      IN - OUT = 0.0000
 PERCENT DISCREPANCY = -0.00     PERCENT DISCREPANCY = -0.00
 TIME SUMMARY AT END OF TIME STEP{day:3d} IN STRESS PERIOD{1:3d}
               SECONDS     MINUTES      HOURS       DAYS        YEARS
 TOTAL TIME    {day*86400}  {day*1440}   {day*24}    {day:.3f}   {day/365:.6f}
""")
    text=''.join(blocks); path.write_text(text,encoding='ascii')
    times={(i,0):i+1 for i in range(180)}
    for schedule in (None,times):
        records=ListingBudgetReader(path,times=schedule,time_unit='days').records
        assert len(records)==180
        assert [r.key for r in records]==list(times)
        assert [r.totim for r in records]==list(times.values())
        assert [r.rates[0].inflow for r in records]==list(times.values())
        assert records[98].volume_totals[0]==99*100//2
        assert records[99].volume_totals[0]==100*101//2
        assert records[-1].volume_totals[0]==180*181//2
    with pytest.raises(BudgetFormatError,match='listing time differs'):
        ListingBudgetReader(path,times={**times,(99,0):101},time_unit='days')
    path.write_text(text.replace('MODEL AT END OF TIME STEP100','MODEL AT END OF TIME STEP***',1))
    with pytest.raises(BudgetFormatError,match='invalid budget block header'):
        ListingBudgetReader(path,times=times,time_unit='days')
    path.write_text(text)
    (fixture/'budget.dat').unlink(); (fixture/'last_heads.bin').unlink()
    dis=fixture/'discret.dat'; dis.write_text(dis.read_text().replace('12 2 1 TR','180 180 1 TR'))
    p=BudgetProject(fixture,shape=(2,2,3),times=times,time_unit='days')
    assert p.cbc is None and not p.errors and len(p.keys)==180
    for day in (1,99,100,180):
        out=tmp_path/f'listing-{day}.csv'
        assert main(['--pmwin',str(fixture),'--totim',str(day),'--export-budget-csv',str(out)])==0
        meta=json.loads(Path(str(out)+'.json').read_text())
        assert meta['source_kind']=='listing' and not meta['warnings']
        assert meta['kstp']==meta['totim']==day and meta['totals']['inflow']==day
        assert not meta['layer_available'] and not meta['zone_available']


def test_signed_zero_export_and_source_priority(fixture,tmp_path):
    from pump_viewer.io.budget.export import _num,export_csv
    listing=fixture/'output.dat'
    # Use exact token matching rather than changing e.g. 10.0000.
    import re
    text=re.sub(r'(?<=\s)0\.0+(?=\s|$)',lambda m:'-'+m[0],listing.read_text())
    listing.write_text(text)
    p=BudgetProject(fixture,shape=(2,2,3),times={(0,0):6,(1,0):12},time_unit='days')
    assert not p.errors and p.listing is not None and p.cbc is not None
    assert math.copysign(1,p.record((1,0)).rate_totals[3])==-1
    for scope,num,source in [('domain',None,'listing'),('layer',0,'cbc')]:
        out=tmp_path/(scope+'.csv'); export_csv(p,(1,0),out,scope,num)
        with out.open(encoding='utf-8-sig') as f:
            rows=list(csv.reader(f))[1:]
        for row in rows:
            for value in row[1:5]:
                if value and float(value)==0: assert not value.startswith('-')
        meta=json.loads(Path(str(out)+'.json').read_text())
        assert meta['source_kind']==source and 'CONSTANT HEAD' in meta['source_note']
        for value in [*meta['totals'].values(),*(t[k] for t in meta['terms'] for k in ('inflow','outflow'))]:
            if value==0: assert math.copysign(1,value)==1
    assert _num(-0.0)==_num(0.0)=='0'
    assert _num(-1e-14)=='-1e-14' and _num(None)=='—'


def test_discrepancy_human_format():
    from pump_viewer.io.budget.export import format_discrepancy
    assert format_discrepancy(-3.2603e-05)=='<0,01 %'
    assert format_discrepancy(0.009)=='<0,01 %'
    assert format_discrepancy(0)=='0,00 %'
    assert format_discrepancy(-0.125)=='-0,12 %'
    assert format_discrepancy(None)=='—'
