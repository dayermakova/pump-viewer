import numpy as np
import pytest
from pump_viewer.core import (StructuredGrid,GridTransform,BoundaryConditions,ModelDataset,
    ModelMetadata,ArrayHeadSource,TimeAxis,TimePoint,TimeUnit)
from pump_viewer.analysis.particles import ParticleTracker,ParticleSeed
from pump_viewer.analysis.section_features import read_barriers


def model(shape=(3,3,5)):
    k,i,j=shape
    g=StructuredGrid(k,i,j,np.full(j,10.),np.full(i,20.),np.full((i,j),100.),
                     np.stack([np.full((i,j),90.-10*n) for n in range(k)]))
    heads=np.full(shape,95.)
    m=ModelDataset(g,GridTransform(g),BoundaryConditions(np.ones(shape,dtype=int)),
      ArrayHeadSource(heads[None],TimeAxis((TimePoint(0,0,1,1,0),),TimeUnit.DAYS)),
      ModelMetadata('synthetic','synthetic','m',TimeUnit.DAYS,hdry=-1e30))
    return m,heads


@pytest.mark.parametrize('axis,coordinate,sign',[(0,0,1),(1,1,-1),(2,2,-1)])
@pytest.mark.parametrize('q',[2.,-2.])
def test_face_sign(axis,coordinate,sign,q):
    m,h=model(); flows=[np.zeros(m.grid.shape) for _ in range(3)]; flows[axis][:]=q
    tr=ParticleTracker(m,h,flows); seed=ParticleSeed((1,1,2))
    for d,direction in [('forward',1),('backward',-1)]:
        p=tr.trace(seed,d); delta=np.diff(p.points[:,coordinate]); assert len(p.cells)>1
        assert np.all(delta*sign*np.sign(q)*direction>=-1e-9)
        assert abs(delta).sum()>0 and p.travel_time is None
        assert p.status in ('edge','stagnant')


def test_stops_and_time():
    m,h=model(); f=[np.zeros(m.grid.shape) for _ in range(3)]; f[0][:]=20
    seed=ParticleSeed((1,1,2)); target=(1,1,3)
    m.boundaries.ibound[target]=0
    p=ParticleTracker(m,h,f,porosity=.25).trace(seed,'forward')
    assert p.status=='inactive' and p.cells==(seed.cell,) and p.points[-1,0]==30
    assert p.travel_time==pytest.approx(.25*10*20*10/20*.5)
    m.boundaries.ibound[target]=1; h[target]=-1e30
    assert ParticleTracker(m,h,f).trace(seed,'forward').status=='dry'
    h[target]=95; m.boundaries.ibound[target]=-1
    assert ParticleTracker(m,h,f).trace(seed,'forward').status=='constant_head'
    m.boundaries.ibound[target]=1
    assert ParticleTracker(m,h,f,barriers=[(seed.cell,target)]).trace(seed,'forward').status=='barrier'
    assert ParticleTracker(m,h,f).trace(seed,'forward').status=='edge'
    assert ParticleTracker(m,h,f,max_cells=1).trace(seed,'forward').status=='limit'


def test_drain_capture_backwards():
    m,h=model(); f=[np.zeros(m.grid.shape) for _ in range(3)]; f[0][:,:,:3]=3
    drain=(1,1,3); m.boundaries.ibound[1,1,0]=-1
    tr=ParticleTracker(m,h,f,drains=[drain]); p=tr.trace(ParticleSeed(drain),'backward')
    assert p.cells[0]==drain and p.cells[-1]==(1,1,0) and p.status=='constant_head'
    forward=tr.trace(ParticleSeed((1,1,1)),'forward')
    assert forward.cells[-1]==drain and forward.status=='drain'
    assert p.points[0,0]==35 and p.points[-1,0]<p.points[0,0]
    assert tr.trace(ParticleSeed(drain),'forward').status=='drain'


def test_hfb_values_and_pmwin_header(tmp_path):
    p=tmp_path/'hfb1.dat'; p.write_text('         2    NHFB total barriers\n2  NBRLAY\n1 1 1 2 0.0\n1 2 1 3 0.01\n0\n0\n')
    bs=read_barriers(p,(3,3,5)); assert [b.hydraulic_characteristic for b in bs]==[0.,.01]
    p.write_text('0 0 1\n2 1 1 1 2 0\n0\n'); bs=read_barriers(p,(3,3,5)); assert bs[0].k==1


def test_zero_field_and_seed_validation():
    m,h=model(); f=[np.zeros(m.grid.shape) for _ in range(3)]; t=ParticleTracker(m,h,f)
    assert t.trace(ParticleSeed((1,1,1))).status=='stagnant'
    with pytest.raises(ValueError): t.trace(ParticleSeed((3,0,0)))
    with pytest.raises(ValueError): ParticleTracker(m,h,f,porosity=0)


def test_confirmed_saturation_not_confined():
    m,h=model(); m.metadata.geometry_provenance['layer_type']='LPF.LAYTYP=[1, 0, 0]'
    h[0]=95.; h[1]=70.; f=[np.zeros(m.grid.shape) for _ in range(3)]; f[0][:]=1.
    tr=ParticleTracker(m,h,f)
    assert tr.trace(ParticleSeed((0,1,2))).points[0,2]==92.5
    assert tr.trace(ParticleSeed((1,1,2))).points[0,2]==85.
    h[0,1,2]=89
    tr=ParticleTracker(m,h,f); p=tr.trace(ParticleSeed((0,1,2)))
    assert p.status=='dry' and p.points[0,2]==95.


def test_horizontal_transition_preserves_local_vertical_fraction_on_step():
    from pump_viewer.core import StructuredGrid,GridTransform,BoundaryConditions,ModelDataset,ModelMetadata
    from pump_viewer.core import ArrayHeadSource,TimeAxis,TimePoint,TimeUnit
    # Three same-layer cells have no absolute vertical overlap: their top and
    # bottom elevations form a staircase. MODPATH-style local Z must continue.
    g=StructuredGrid(1,1,3,np.full(3,10.),np.array([20.]),
        np.array([[100.,80.,70.]]),np.array([[[90.,70.,60.]]]))
    h=np.array([[[95.,75.,65.]]])
    m=ModelDataset(g,GridTransform(g),BoundaryConditions(np.ones(g.shape,dtype=int)),
        ArrayHeadSource(h[None],TimeAxis((TimePoint(0,0,1,1,0),),TimeUnit.DAYS)),
        ModelMetadata('stepped','synthetic','m',TimeUnit.DAYS,hdry=-1e30))
    flows=[np.zeros(g.shape) for _ in range(3)]
    flows[0][0,0,:]=10.
    m.boundaries.ibound[0,0,0]=-1  # specified-head cell is the upstream boundary
    p=ParticleTracker(m,h,flows).trace(ParticleSeed((0,0,2)),'backward')
    assert p.cells==((0,0,2),(0,0,1),(0,0,0))
    assert p.status=='constant_head'
    assert p.status!='geometry'
    # The same relative height (0.5) maps to different absolute elevations.
    for expected in (65.,75.):
        assert np.any(np.isclose(p.points[:,2],expected))


def test_backward_path_stops_at_recharge_roof():
    m,h=model(shape=(1,1,1))
    flows=[np.zeros(m.grid.shape) for _ in range(3)]
    flows[0][0,0,0]=10.
    tr=ParticleTracker(m,h,flows,recharge={(0,0,0):10.})
    p=tr.trace(ParticleSeed((0,0,0)),'backward')
    assert p.status=='recharge'
    assert p.cells==((0,0,0),)
    assert p.points[-1,2]==pytest.approx(m.grid.top[0,0])


def test_calculate_particles_reads_recharge_from_shared_cbc(tmp_path):
    from types import SimpleNamespace
    from pump_viewer.analysis.particles import calculate_particles
    from pump_viewer.io.budget import FACE_TERMS
    m,h=model(shape=(1,1,1))
    right,front,lower=(np.zeros(m.grid.shape) for _ in range(3))
    lower[0,0,0]=10.
    drains=np.array([[[-1.]]]); recharge=np.array([[[10.]]])
    class CBC:
        path=tmp_path/'budget.dat'
        keys=((0,0),)
        def totim(self,index): return 1.
        def get_terms(self,index): return FACE_TERMS+('DRAINS','RECHARGE')
        def face_flows(self,index): return right,front,lower
        def read_term(self,index,name): return {'DRAINS':drains,'RECHARGE':recharge}[name]
    (tmp_path/'budget.dat').touch()
    project=SimpleNamespace(cbc=CBC(),errors=[])
    result=calculate_particles(m,project,0,layers=(0,),direction='backward')
    assert result.paths[0].status=='recharge'
    assert result.metadata['status_counts']=={'recharge':1}
