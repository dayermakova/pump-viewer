"""Real adapter/CI fixture and optional real mm4; no synthetic substitution."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import numpy as np
import pytest
from pump_viewer.analysis import SectionLine, SectionService, BaselineMapping
from pump_viewer.ui.model import open_scenario, load_baseline
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.cli import main, _time_index

ROOT=Path(__file__).resolve().parents[2]

@pytest.fixture
def ci_project(tmp_path):
    spec=importlib.util.spec_from_file_location('section_fixture',ROOT/'build'/'make_ci_fixture.py')
    fixture=importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
    return fixture.make_fixture(tmp_path)


def test_ci_fixture_section(ci_project):
    pump,base,mapping=open_scenario(*ci_project)
    try:
        profile=SectionService().calculate(pump,SectionLine.row(1),_time_index(pump.heads.time_axis,12),base,mapping)
        assert profile.totim==12 and profile.heads.shape==(2,3)
        np.testing.assert_allclose(profile.heads,[[88,np.nan,86],[67,66,65]],equal_nan=True)
        np.testing.assert_allclose(profile.drawdown,[[3,np.nan,3],[3,3,3]],equal_nan=True)
        np.testing.assert_allclose(profile.geometry.edges,[0,10,30,60])
        np.testing.assert_array_equal(profile.geometry.top,[[90,91,92],[70,70,70]])
        np.testing.assert_array_equal(profile.geometry.bottom,[[70,70,70],[50,50,50]])
        with pytest.raises(ValueError,match='not saved'): _time_index(pump.heads.time_axis,11)
    finally:
        base.close(); pump.close()


def test_mm4_real_section():
    directory=os.getenv('PMWIN_MM4_DIR'); baseline=os.getenv('PUMP_VIEWER_BASELINE')
    if not directory or not baseline:
        pytest.skip('Нужны PMWIN_MM4_DIR и PUMP_VIEWER_BASELINE')
    root=Path(directory)
    if not all(p.is_file() for p in (root/'discret.dat',root/'bas.dat',Path(baseline))) or not any((root/n).is_file() for n in ('heads.dat','last_heads.bin')):
        pytest.skip('Отсутствуют файлы настоящей mm4')
    pump=PmwinAdapter(root).load(); base=None
    try:
        if (root/'heads.dat').is_file():
            assert Path(pump.heads.path).name=='heads.dat'
        base=load_baseline(pump,baseline)
        mapping=BaselineMapping(steady_baseline_index=0)
        index=_time_index(pump.heads.time_axis,180)
        service=SectionService()
        profile=service.calculate(pump,SectionLine.column(104),index,base,mapping)
        assert profile.heads.shape==(5,208) and profile.totim==180
        assert profile.geometry.rows[104]==104 and profile.geometry.columns[104]==104
        assert profile.geometry.distance[104]==pytest.approx(1045,abs=1e-10)
        np.testing.assert_allclose(profile.heads[:,104],[149.34988403320312,149.24453735351562,
            149.13633728027344,136.21388244628906,123.30000305175781],rtol=0,atol=0)
        np.testing.assert_allclose(profile.drawdown[:,104],[6.151689677210612,5.9556365115182075,
            5.754266448695063,2.875934970832702,-3.051757815342171e-6],rtol=0,atol=2e-12)
        np.testing.assert_allclose(profile.geometry.top[:,104],[155.2,147.3,147.,134.2,118.],rtol=0,atol=1e-5)
        np.testing.assert_allclose(profile.geometry.bottom[:,104],[147.3,147.,134.2,118.,110.],rtol=0,atol=1e-5)
        dry=service.calculate(pump,SectionLine.row(92),index,base,mapping)
        assert dry.dry[0,103] and np.isnan(dry.heads[0,103]) and np.isnan(dry.drawdown[0,103])
    finally:
        if base is not None: base.close()
        pump.close()


@pytest.mark.parametrize('flag',['--export-map','--export-3d','--export-section'])
def test_export_requires_model(flag,capsys):
    args=[flag,'out.png']+(['--section-row','1'] if flag=='--export-section' else [])
    with pytest.raises(SystemExit) as exc: main(args)
    assert exc.value.code==2
    assert 'PNG exports require --pmwin or --modflow' in capsys.readouterr().err


@pytest.mark.parametrize('extra',[[],['--section-row','0'],['--section-row','1','--section-column','2'],
    ['--section-segment','nan','0','1','1'],['--section-row','1','--mode','drawdown']])
def test_invalid_section_cli(extra):
    with pytest.raises(SystemExit) as exc: main(['--pmwin','.','--export-section','out.png',*extra])
    assert exc.value.code==2


def run_cli(args):
    env=os.environ.copy(); env['QT_QPA_PLATFORM']='offscreen'; env['PYTHONPATH']=str(ROOT/'src')+os.pathsep+env.get('PYTHONPATH','')
    return subprocess.run([sys.executable,'-m','pump_viewer',*map(str,args)],cwd=ROOT,env=env,
                          capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=90)


@pytest.mark.parametrize('line_args', [['--section-row','2'],['--section-column','2'],
                                      ['--section-segment','-5','17','65','17']])
def test_batch_section_png(ci_project,tmp_path,line_args):
    pytest.importorskip('PySide6')
    pump,base=ci_project; output=tmp_path/'разрез.png'
    result=run_cli(['--pmwin',pump,'--baseline',base,'--export-section',output,'--mode','drawdown',
                    '--totim','12','--ve','3','--layer','99',*line_args])
    assert result.returncode==0,result.stdout+result.stderr
    assert output.stat().st_size>100 and output.read_bytes()[:8]==b'\x89PNG\r\n\x1a\n'
    info=json.loads(output.with_suffix('.png.json').read_text(encoding='utf-8'))
    assert info['view']=='section' and info['totim']==12 and info['nlay']==2
    assert info['data_mode']=='drawdown' and info['vertical_exaggeration']==3
    assert info['color_range']==[3,3] and info['baseline_source_files'] and 'LENUNI=0' in info['length_unit_convention']
    assert info['line']['kind']=={'--section-row':'row','--section-column':'column','--section-segment':'segment'}[line_args[0]]
    if line_args[0]=='--section-segment': assert info['line']['distance_range']==pytest.approx([5,65])
    result=run_cli(['--pmwin',pump,'--export-section',tmp_path/'missing.png','--section-row','1','--totim','11'])
    assert result.returncode==2 and 'not saved' in result.stderr and not (tmp_path/'missing.png').exists()


def test_old_batch_exports_unchanged(ci_project,tmp_path):
    pytest.importorskip('PySide6'); pytest.importorskip('pyvista'); pytest.importorskip('pyvistaqt')
    pump,base=ci_project; map_png=tmp_path/'map.png'; block_png=tmp_path/'block.png'
    result=run_cli(['--pmwin',pump,'--baseline',base,'--totim','12','--mode','drawdown',
                    '--export-map',map_png,'--export-3d',block_png,'--export-timeout','35'])
    if result.returncode and any(x in result.stderr.lower() for x in ('failed to initialize opengl','bad x server connection','no opengl context','could not initialize gl','failed to create opengl context')):
        pytest.skip('OpenGL backend unavailable; CPU section calculation and PNG checked separately: '+result.stderr[-400:])
    assert result.returncode==0,result.stdout+result.stderr
    for png,view in ((map_png,'map'),(block_png,'block')):
        assert png.stat().st_size>100
        info=json.loads(png.with_suffix('.png.json').read_text(encoding='utf-8'))
        assert info['view']==view and info['totim']==12


def test_cli_stats_without_qt(ci_project):
    pump,base=ci_project
    result=run_cli(['--pmwin',pump,'--baseline',base,'--section-stats','--section-row','2','--totim','12','--mode','drawdown'])
    assert result.returncode==0,result.stderr
    report=json.loads(result.stdout)
    assert report['totim']==12 and report['layers'][0]['raw_drawdown']['min']==3
    assert report['layers'][0]['inactive']==1
    assert report['layers'][1]['shown_drawdown']['count']==3


def test_cli_head_png_no_baseline(ci_project,tmp_path):
    pytest.importorskip('PySide6')
    pump,_=ci_project; out=tmp_path/'head.png'
    result=run_cli(['--pmwin',pump,'--export-section',out,'--section-row','2','--totim','12'])
    assert result.returncode==0,result.stderr
    info=json.loads(out.with_suffix('.png.json').read_text(encoding='utf-8'))
    assert info['section_scale_policy']=='head' and info['baseline_source_files'] is None
    assert info['color_range'] is not None and info['section_scale_details']['target_layers']==[1,2]
    assert info['quality_statistics']['layers'][0]['shown_head']['count']==2


@pytest.mark.parametrize('policy,extra,expected',[('robust',[],[3,3]),('global',[],[3,3]),('legacy',[],[3,3]),('manual',['--vmin','0','--vmax','8'],[0,8])])
def test_cli_section_scale_options(ci_project,tmp_path,policy,extra,expected):
    pytest.importorskip('PySide6')
    pump,base=ci_project; out=tmp_path/'section.png'
    result=run_cli(['--pmwin',pump,'--baseline',base,'--export-section',out,'--section-row','2','--mode','drawdown','--section-scale',policy,*extra])
    assert result.returncode==0,result.stderr
    info=json.loads(out.with_suffix('.png.json').read_text(encoding='utf-8'))
    assert info['section_scale_policy']==policy and info['color_range']==expected
