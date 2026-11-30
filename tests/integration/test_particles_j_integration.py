import importlib.util
import os
from pathlib import Path
import numpy as np
import pytest
from pump_viewer.analysis.particles import calculate_particles
from pump_viewer.analysis.section_features import read_drains,read_barriers
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.io.budget import BudgetProject
from pump_viewer.cli import main

ROOT=Path(__file__).resolve().parents[2]

@pytest.fixture
def ci(tmp_path):
    spec=importlib.util.spec_from_file_location('j_fixture',ROOT/'build/make_ci_fixture.py')
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod.make_fixture(tmp_path)[0]


def test_j_ci_fixture(ci):
    m=PmwinAdapter(ci).load()
    try:
        project=BudgetProject.from_dataset(m); c=project.cbc
        assert c.arrays_read==0
        r=calculate_particles(m,project,0,layers=(1,),direction='backward')
        assert c.arrays_read==5 and r.metadata['totim']==12 and r.metadata['seed_cells']==[[2,1,2]]
        p=r.paths[0]; assert p.cells[0]==(1,0,1) and p.cells[1]==(0,0,1)
        assert p.points[-1,2]>p.points[0,2] and p.status=='recharge' and p.travel_time is None
        (ci/'budget.dat').unlink(); missing=BudgetProject.from_dataset(m)
        with pytest.raises(ValueError,match='No CBC flow data'): calculate_particles(m,missing,0)
    finally: m.close()


def test_j_real_mm4():
    value=os.getenv('PMWIN_MM4_DIR')
    if not value: pytest.skip('Set PMWIN_MM4_DIR to an external mm4 test dataset')
    root=Path(value)
    if not (root/'budget.dat').is_file(): pytest.skip('No budget.dat in PMWIN_MM4_DIR')
    m=PmwinAdapter(root).load()
    try:
        p=BudgetProject.from_dataset(m); assert p.cbc is not None and p.cbc.arrays_read==0, p.errors
        idx=next(i for i,t in enumerate(m.heads.time_axis.points) if t.totim==180.)
        r=calculate_particles(m,p,idx,layers=(0,2))
        assert p.cbc.arrays_read==5  # three face arrays + DRAINS + RECHARGE
        assert r.metadata['status_counts'].get('geometry',0)==0
        drains=read_drains(root/'drn.dat',m.grid.shape,1)[0]
        cells={(d.k,d.i,d.j) for d in drains if d.k in (0,2)}
        assert len(cells)==318 and {q.seed.cell for q in r.paths}==cells
        assert sum(c[0]==0 for c in cells)==70 and sum(c[0]==2 for c in cells)==248
        bs=read_barriers(root/'hfb1.dat',m.grid.shape); assert len(bs)==36
        blocked={frozenset(((b.k,*b.first),(b.k,*b.second))) for b in bs if b.hydraulic_characteristic==0}
        assert r.metadata['barrier_count']==len(blocked)
        assert any(len(q.cells)>1 for q in r.paths if q.seed.cell[0]==0)
        assert any(len(q.cells)>1 for q in r.paths if q.seed.cell[0]==2)
        for q in r.paths:
            k,i,j=q.seed.cell; x,y=m.transform.cell_center(i,j)
            np.testing.assert_allclose(q.points[0,:2],[x,y],atol=1e-8)
            assert np.all((q.points[:,0]>=-1e-8)&(q.points[:,0]<=m.grid.delr.sum()+1e-8))
            assert np.all((q.points[:,1]>=-1e-8)&(q.points[:,1]<=m.grid.delc.sum()+1e-8))
            assert np.all((q.points[:,2]>=m.grid.botm.min()-1e-8)&(q.points[:,2]<=m.grid.top.max()+1e-8))
            for a,b in zip(q.cells,q.cells[1:]):
                assert sum(abs(x-y) for x,y in zip(a,b))==1
                assert frozenset((a,b)) not in blocked
    finally: m.close()


def test_j_cli_missing_project(capsys):
    with pytest.raises(SystemExit) as e: main(['--export-particles','not-created.png'])
    assert e.value.code==2


def test_j_barrier_from_package_and_cbc(ci):
    (ci/'hfb1.dat').write_text('1  NHFB\n1  NBRLAY\n1 2 1 3 0\n0\n')
    m=PmwinAdapter(ci).load()
    try:
        r=calculate_particles(m,BudgetProject.from_dataset(m),0,layers=(1,))
        assert r.metadata['barrier_count']==1
        p=r.paths[0]
        assert p.status=='barrier' and p.cells==((1,0,1),(0,0,1))
    finally: m.close()


def test_natural_scenario_uses_distinct_project(ci,tmp_path):
    import shutil
    from pump_viewer.analysis.particles import load_natural,calculate_scenarios
    from pump_viewer.io.budget import CellByCellBudgetSource
    from struct import pack
    natural_dir=tmp_path/'natural'; shutil.copytree(ci,natural_dir)
    # Independent synthetic CBC, only the two required steps and face flows;
    # no DRAINS. Semen positions must still come from the pumping project.
    c=CellByCellBudgetSource(natural_dir/'budget.dat',(2,2,3))
    arrays=[(rec,c.read_record(rec)) for rec in c.records if rec.name!='DRAINS']
    with (natural_dir/'budget.dat').open('wb') as f:
        for rec,a in arrays:
            f.write(pack('<ii16siii',rec.kstp+1,rec.kper+1,rec.name.encode().ljust(16),3,2,2)); f.write(a.astype('<f4').tobytes())
    (natural_dir/'output.dat').unlink()
    m=PmwinAdapter(ci).load(); natural=None
    try:
        project=BudgetProject.from_dataset(m)
        natural=load_natural(m,natural_dir)
        results=calculate_scenarios(m,project,0,natural=natural,scenario='both',layers=(1,))
        assert [r.metadata['scenario'] for r in results]==['pumping','natural']
        assert results[0].metadata['seed_cells']==results[1].metadata['seed_cells']
        assert results[0].metadata['source']!=results[1].metadata['source']
        assert calculate_scenarios(m,project,0,natural=natural,scenario='natural',layers=(1,))[0].metadata['seed_cells']==[[2,1,2]]
        with pytest.raises(ValueError,match='No explicit'): calculate_scenarios(m,project,0,scenario='natural',layers=(1,))
    finally:
        if natural: natural[0].close()
        m.close()


def test_j_cli_no_cbc_without_graphics(ci,tmp_path,capsys):
    (ci/'budget.dat').unlink(); out=tmp_path/'particles.png'
    assert main(['--pmwin',str(ci),'--totim','12','--export-particles',str(out)])==2
    assert 'No CBC flow data' in capsys.readouterr().err
    assert not out.exists() and not Path(str(out)+'.json').exists()
