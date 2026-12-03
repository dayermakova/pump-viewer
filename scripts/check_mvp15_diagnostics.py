#!/usr/bin/env python3
"""Independent checks of diagnostic exports from the accepted fixtures."""
import argparse
import json
from pathlib import Path
import math


def load(path):
    m=json.loads(path.read_text()); assert path.with_suffix('.png').read_bytes().startswith(b'\x89PNG'); return m


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('work',type=Path); p.add_argument('--real',action='store_true'); p.add_argument('--mm4',action='store_true'); a=p.parse_args(); w=a.work
    m=load(w/'pmwin.json'); assert m['shape']==[2,2,3] and m['totim']==12 and m['active']==m['valid']==11 and m['inactive']==1
    assert len(m['budget_steps'])==2 and all(r['inflow']==r['outflow']==10 and r['percent_discrepancy']==0 for r in m['budget_steps'])
    assert m['counts']['dry']==0 and m['markers']['hdry'] is None
    if a.real:
        for name in ('dis','disv'):
            m=load(w/(name+'.json')); assert m['grid']==name.upper() and m['valid']==8 and m['gradient_edges']==10 and m['counts']['high_gradient']==8
            assert all(m['counts'][k]==0 for k in ('dry','noflow','above_top','below_bottom'))
            assert all(math.isclose(r['gradient'],.1,abs_tol=1e-7) for r in m['issues'])
            assert len(m['budget_steps'])==1 and abs(m['budget_steps'][0]['percent_discrepancy'])<1e-5
        m=load(w/'rerun.json'); assert m['totim']==11 and len(m['budget_steps'])==11
        assert len({(r['kstp'],r['kper']) for r in m['solver']['steps'] if r['metric']=='outer_dvmax'})==11
    if a.mm4:
        m=load(w/'mm4.json'); assert m['shape']==[5,208,209] and m['totim']==180
        assert len(m['budget_steps'])==180
        last=[r for r in m['budget_steps'] if r['totim']==180]; assert len(last)==1 and last[0]['source']=='listing'
        assert math.isclose(last[0]['percent_discrepancy'],-.03,abs_tol=.005)
        print('mm4:',m['counts'],'budget steps:',len(m['budget_steps']),'last discrepancy:',last[0]['percent_discrepancy'])
    print('PASS: PMWIN known domain balance and cell counts'+('; analytic DIS/DISV and MF6 runner diagnostics' if a.real else '')+('; mm4 180 saved budgets verified' if a.mm4 else ''))

if __name__=='__main__': main()
