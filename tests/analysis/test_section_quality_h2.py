"""Section quality is independent of the accepted module D numerical values."""
import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping, DrawdownService, SectionLine, SectionService
from pump_viewer.analysis.section_quality import scan_section_scale, scan_section_head_scale, profile_statistics, target_layers
from pump_viewer.analysis.section_features import read_barriers, read_drains, load_features


def test_explicit_layer_policy(make_dataset):
    shape=(5,2,4)
    base_h=np.full(shape,200.)
    h=np.stack([base_h.copy(),base_h.copy()])
    h[0,0]=198.; h[1,0]=194.; h[:,2]=195.
    h[:,3,0,0]=0.             # suspicious L4 start-like value
    h[:,3,0,1]=120.           # suspicious L4 below its bottom (160)
    h[:,3,0,2]=170.           # large but not below bottom: retain as valid
    base_h[3,0,3]=0.          # invalid comparison, head remains valid
    h[:,0,1,0]=-1e30          # confirmed dry marker
    h[:,2,1,1]=-999.99       # confirmed HNOFLO, not dry
    h[:,4]=1.                # confined lower horizon: don't falsely mask
    ib=np.ones(shape,int); ib[4]=-1
    ib[0,1,1]=0
    pump=make_dataset(h,ibound=ib); base=make_dataset(base_h[None],ibound=ib)
    pump.metadata.geometry_provenance.update(section_target_layers='0,2', section_checked_layers='0,3'); base.metadata.geometry_provenance.update(section_target_layers='0,2', section_checked_layers='0,3')
    mapping=BaselineMapping(steady_baseline_index=0)
    p=SectionService().calculate(pump,SectionLine.row(0),1,base,mapping)
    assert p.suspect[3].tolist()==[True,True,False,False]
    assert p.baseline_suspect[3].tolist()==[False,False,False,True]
    assert not p.dry[3].any()
    assert np.isnan(p.drawdown[3,[0,1,3]]).all()
    assert p.drawdown[3,2]==30 and p.heads[3,3]==200
    assert p.drawdown[4,0]==199  # confined layer remains valid, not in robust scale
    assert p.raw_drawdown[3,0]==200
    assert DrawdownService().calculate(pump,base,mapping,1)[3,0,0]==200
    r=scan_section_scale(pump,base,mapping)
    assert r.layers==(0,2) and r.robust[1]==6 and r.robust[0]<=2
    assert r.global_range[1]==199 and r.suspect_count==6 and r.frames==2
    assert target_layers(pump)==(0,2)
    stats=profile_statistics(p,pump)['layers'][3]
    assert stats['raw_drawdown']['max']==200 and stats['shown_drawdown']['max']==30
    assert stats['suspect_head']==2 and stats['suspect_baseline']==1
    assert stats['largest_raw_abs_drawdown'][0]['suspect']
    p2=SectionService().calculate(pump,SectionLine.row(1),1,base,mapping)
    assert p2.dry[0,0] and p2.inactive[0,1] and not p2.dry[2,1] and not p2.valid[2,1]


def test_unknown_confined_and_convertible_below_bottom(make_dataset):
    h=np.full((1,2,2,3),10.)
    pump=make_dataset(h)
    p=SectionService().calculate(pump,SectionLine.row(0),0)
    assert p.valid.all() and not p.suspect.any()
    pump.metadata.geometry_provenance['layer_type']='LPF.LAYTYP=[0, 1]'
    p=SectionService().calculate(pump,SectionLine.row(0),0)
    assert p.valid[0].all() and p.suspect[1].all() and not p.dry.any()
    pump.metadata.geometry_provenance['layer_type']='BCF6.LAYCON=[2, 3]'
    p=SectionService().calculate(pump,SectionLine.row(0),0)
    assert p.valid[0].all() and p.suspect[1].all()


def test_fixed_percentile_excludes_outlier_and_target_layers(make_dataset):
    h=np.full((2,2,20,20),200.); b=np.full((1,2,20,20),200.)
    h[0,0]=198.; h[1,0]=194.; h[:,1]=110.; h[0,0,0,0]=100.
    pump=make_dataset(h); base=make_dataset(b)
    m=BaselineMapping(steady_baseline_index=0)
    r=scan_section_scale(pump,base,m,percentile=98,layers=(0,))
    assert r.robust==(2.,6.) and r.global_range==(2.,100.)
    with pytest.raises(ValueError): scan_section_scale(pump,base,m,layers=(2,))
    with pytest.raises(ValueError): scan_section_scale(pump,base,m,percentile=0)


def test_drn_hfb_classic_intersection_and_period(make_dataset,tmp_path):
    h=np.full((2,2,2,3),200.)
    pump=make_dataset(h); pump.metadata.source_format='pmwin'
    # Read the NAM rather than assuming arbitrary files in the directory.
    (tmp_path/'mm.nam').write_text('DRN 10 drn.dat\nHFB 11 hfb1.dat\n')
    (tmp_path/'drn.dat').write_text('2 0\n2\n1 1 2 195 100\n2 1 3 199 100\n-1\n')
    (tmp_path/'hfb1.dat').write_text('2\n1\n1 1 1 2 0.01\n1\n1 2 2 2 0.1\n')
    pump.metadata.source_files=(str(tmp_path/'discret.dat'),)
    assert len(read_drains(tmp_path/'drn.dat',pump.grid.shape,2)[1])==2
    p=SectionService().calculate(pump,SectionLine.row(0),0)
    assert len(p.markers)==3
    assert p.markers[0]['distance']==1.5 and p.markers[0]['elevation_in_cell']
    assert p.markers[1]['elevation']==199 and p.markers[1]['display_elevation']==185
    assert p.markers[2]['kind']=='HFB' and p.markers[2]['distance']==1
    assert len(p.geometry.features.sources)==2 and not p.geometry.features.warnings
    reverse=SectionService().calculate(pump,SectionLine.segment((3,1.5),(0,1.5)),0)
    assert reverse.markers[-1]['distance']==2
    col=SectionService().calculate(pump,SectionLine.column(1),0)
    assert [m['kind'] for m in col.markers]==['DRN','HFB']
    assert col.markers[-1]['layer']==2 and col.markers[-1]['distance']==1
    (tmp_path/'hfb1.dat').write_text('1\n1\n1 1 2 2 0.1\n0\n')
    features=load_features(pump)
    assert not features.barriers and features.warnings and features.drains


def test_hfb6_and_modern_drn(tmp_path):
    path=tmp_path/'hfb'; path.write_text('0 0 1\n2 1 1 1 2 0.01\n0\n')
    assert read_barriers(path,(2,2,3),modern=True)[0].k==1
    path.write_text('PARAMETER 0 0\n2 0\n1 0\n1 1 1 20 1\n0 0\n')
    assert [len(d) for d in read_drains(path,(2,2,3),2,modern=True)]==[1,0]


def test_head_scale_uses_configured_layers(make_dataset):
    h=np.full((2,5,20,20),195.,dtype=float)
    h[:,2]=175.
    h[:,1]=0.25       # unrelated aquitard outlier must not enter the scale
    h[:,4]=158.          # lower horizon is also outside the L1+L3 scale
    h[0,0,0,0]=130.       # one valid but isolated L1 extreme is clipped by P5
    botm=np.stack([np.full((20,20),100.-10*k) for k in range(5)])
    pump=make_dataset(h,top=np.full((20,20),200.),botm=botm)
    pump.metadata.source_format='pmwin'; pump.metadata.geometry_provenance['section_target_layers']='0,2'
    result=scan_section_head_scale(pump,percentile=90.)
    assert result.layers==(0,2)
    assert result.robust==pytest.approx((175.,195.))
    assert result.active_count==1600 and result.frames==2


def test_pmwin_feature_loader_finds_known_hfb_without_nam(make_dataset,tmp_path):
    h=np.full((1,2,2,3),190.)
    pump=make_dataset(h)
    pump.metadata.source_format='pmwin'; pump.metadata.geometry_provenance['section_target_layers']='0,2'
    pump.metadata.source_files=(str(tmp_path/'discret.dat'),)
    (tmp_path/'hfb1.dat').write_text('1  NHFB total barriers\n1  NBRLAY\n1 1 1 2 0.0\n0\n')
    features=load_features(pump)
    assert len(features.barriers)==1
    assert features.barriers[0].hydraulic_characteristic==0.
    assert features.sources==(str(tmp_path/'hfb1.dat'),)
    assert not features.warnings
    (tmp_path/'mm.nam').write_text('HFB1 50 hfb1.dat\n')
    named=load_features(pump)
    assert len(named.barriers)==1 and named.barriers[0].hydraulic_characteristic==0.
