"""Independent cell-exact geometry and values, no Qt or model files."""
import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping, ScaleScanner, SectionLine, SectionService


def make_pair(make_dataset, nlay=2):
    # 2x3 non-square grid, uneven physical widths and heights. Unique values and elevations.
    shape = (nlay, 2, 3)
    a = np.arange(np.prod(shape),dtype=float).reshape(shape)+100
    b = a+20
    top = np.array([[200.,201.,202.],[190.,191.,192.]])
    botm = np.stack([top-(k+1)*5 for k in range(nlay)])
    pump = make_dataset(np.stack([a,b]), delr=[10.,20.,30.],top=top,botm=botm)
    base = make_dataset((a+3)[None], delr=[10.,20.,30.],top=top,botm=botm)
    pump.grid.delc = np.array([5.,15.]); base.grid.delc = pump.grid.delc.copy()
    return pump,base,a,b


@pytest.mark.parametrize('nlay',[2,5])
def test_row_column_geometry_and_values(make_dataset,nlay):
    pump,base,a,b = make_pair(make_dataset,nlay)
    service = SectionService(); mapping=BaselineMapping(steady_baseline_index=0)
    row = service.calculate(pump,SectionLine.row(1),1,base,mapping)
    assert row.totim == 2 and row.time_index == 1
    assert row.geometry.start == (0.,7.5) and row.geometry.end == (60.,7.5)
    np.testing.assert_array_equal(row.geometry.rows,[1,1,1])
    np.testing.assert_array_equal(row.geometry.columns,[0,1,2])
    np.testing.assert_allclose(row.geometry.edges,[0,10,30,60])
    np.testing.assert_array_equal(row.heads,b[:,1,:])
    np.testing.assert_array_equal(row.drawdown,(a+3-b)[:,1,:])
    np.testing.assert_array_equal(row.geometry.top,np.stack([pump.grid.layer_top(k)[1] for k in range(nlay)]))
    np.testing.assert_array_equal(row.geometry.bottom,pump.grid.botm[:,1,:])
    col = service.calculate(pump,SectionLine.column(1),0,base,mapping)
    assert col.geometry.start == (20.,20.) and col.geometry.end == (20.,0.)
    np.testing.assert_array_equal(col.geometry.rows,[0,1])
    np.testing.assert_array_equal(col.geometry.columns,[1,1])
    np.testing.assert_allclose(col.geometry.edges,[0,5,20])
    np.testing.assert_array_equal(col.heads,a[:,:,1])
    np.testing.assert_array_equal(col.drawdown,(a+3-a)[:,:,1])
    assert col.geometry.locate(2.5,199.)==(0,0)
    assert col.geometry.locate(2.5,1000.) is None
    assert col.geometry.locate(-1.,199.) is None


def test_arbitrary_and_reversed_diagonal(make_dataset):
    pump,_,a,_ = make_pair(make_dataset)
    # SW->NE: x=10 at t=1/6, x=30 at t=1/2, y=15 at t=3/4.
    line=SectionLine.segment((0,0),(60,20))
    result=SectionService().calculate(pump,line,0)
    g=result.geometry
    assert list(zip(g.rows,g.columns))==[(1,0),(1,1),(1,2),(0,2)]
    np.testing.assert_allclose(g.edges,np.hypot(60,20)*np.array([0,1/6,1/2,3/4,1]))
    np.testing.assert_array_equal(result.heads,a[:,g.rows,g.columns])
    assert result.drawdown is None and result.drawdown_valid is None
    reverse=SectionService.geometry(pump,SectionLine.segment((60,20),(0,0)))
    np.testing.assert_array_equal(reverse.rows,g.rows[::-1]); np.testing.assert_array_equal(reverse.columns,g.columns[::-1])
    np.testing.assert_allclose(np.diff(reverse.edges),np.diff(g.edges)[::-1])


def test_clip_and_degenerate_and_corner(make_dataset):
    pump,_,_,_=make_pair(make_dataset)
    g=SectionService.geometry(pump,SectionLine.segment((-5,17),(70,17)))
    assert g.clipped_start==(0.,17.) and g.clipped_end==(60.,17.) and g.warnings
    np.testing.assert_allclose(g.edges,[5,15,35,65])
    assert list(zip(g.rows,g.columns))==[(0,0),(0,1),(0,2)]
    # Exact corner crossing at (10,15) does not create a zero-length cell.
    g=SectionService.geometry(pump,SectionLine.segment((0,10),(20,20)))
    assert list(zip(g.rows,g.columns))==[(1,0),(0,1)]
    # Boundary tie goes to north/east interior.
    g=SectionService.geometry(pump,SectionLine.segment((0,15),(60,15)))
    assert list(g.rows)==[0,0,0]
    for line in (SectionLine.segment((-5,-5),(-2,-2)),SectionLine.segment((1,1),(1,1)),
                 SectionLine.segment((0,0),(float('nan'),1)),SectionLine.row(2),SectionLine.column(-1)):
        with pytest.raises(ValueError): SectionService.geometry(pump,line)


def test_transform_and_orientation(make_dataset):
    pump,_,_,_=make_pair(make_dataset)
    pump.transform.row_zero_north=False
    pump.transform.col_zero_west=False
    pump.transform.x_origin=1000.; pump.transform.y_origin=-200.; pump.transform.rotation_deg=32.
    line=SectionLine.row(0)
    g=SectionService.geometry(pump,line)
    assert g.start==(0.,2.5) and list(g.columns)==[2,1,0]
    np.testing.assert_allclose(g.edges,[0,30,50,60])
    assert list(g.rows)==[0,0,0]
    g=SectionService.geometry(pump,SectionLine.column(0))
    assert g.start==(55.,20.) and list(g.rows)==[1,0]
    np.testing.assert_allclose(g.edges,[0,15,20])


def test_masks_and_fixed_scale(make_dataset):
    shape=(2,2,3)
    a=np.arange(np.prod(shape),dtype=float).reshape(shape)+100
    b=a+2
    a[0,0,0]=np.float32(-1e30)
    b[1,0,2]=-1e30
    ibound=np.ones(shape,int); ibound[0,0,1]=0
    pump=make_dataset(a[None],ibound=ibound)
    base=make_dataset(b[None],ibound=ibound)
    mapping=BaselineMapping(steady_baseline_index=0)
    profile=SectionService().calculate(pump,SectionLine.row(0),0,base,mapping)
    assert profile.dry[0,0] and profile.inactive[0,1]
    assert not profile.valid[0,0] and not profile.valid[0,1]
    assert np.isnan(profile.heads[0,:2]).all() and np.isnan(profile.drawdown[0,:2]).all()
    assert profile.valid[1,2] and not profile.drawdown_valid[1,2]
    assert np.isnan(profile.drawdown[1,2])
    assert profile.drawdown[0,2]==2 and profile.drawdown[1,0]==2
    scale=ScaleScanner().scan(pump,base,mapping)
    assert scale.minimum==scale.maximum==2 and scale.valid_cell_count==9
    with pytest.raises(IndexError): SectionService().calculate(pump,SectionLine.row(0),1,base,mapping)
    with pytest.raises(ValueError,match='baseline'): SectionService().calculate(pump,SectionLine.row(0),0,base,None)


def test_masked_frame_missing_values(make_dataset):
    pump=make_dataset(np.ones((1,2,2,3)))
    g=SectionService.geometry(pump,SectionLine.row(0))
    heads=np.ma.array(pump.get_heads(0),mask=False)
    heads.mask[1,0,1]=True
    profile=SectionService.from_frame(pump,g,0,heads)
    assert not profile.valid[1,1] and np.isnan(profile.heads[1,1])


def test_shared_frame_and_head_scale_preserve_source_mask(make_dataset):
    from pump_viewer.ui.model import compute_bundle
    from pump_viewer.ui.head_scale import scan_head_ranges
    pump=make_dataset(np.ones((1,2,2,3)))
    masked=np.ma.array(pump.get_heads(0),mask=False)
    masked[0,0,0]=1e15
    masked.mask[0,0,0]=True
    pump.get_heads=lambda _: masked
    bundle=compute_bundle(pump,None,None,0,0,0)
    assert not bundle.valid_mask[0,0,0]
    assert scan_head_ranges(pump)==((1.,1.),(1.,1.))
    g=SectionService.geometry(pump,SectionLine.row(0))
    assert np.isnan(SectionService.from_frame(pump,g,0,bundle.heads).heads[0,0])
