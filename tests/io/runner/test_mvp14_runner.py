"""Solver runner tests: independent dummy process plus optional real USGS solvers."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

import numpy as np
import pytest
from pump_viewer.io.runner.engine import plan, run, inspect, convergence, RunError


def snapshot(folder):
    return {str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in folder.rglob('*') if p.is_file()}


def mf6_input(root):
    root.mkdir()
    files={
        'mfsim.nam':'BEGIN TIMING\n TDIS6 flow.tdis\nEND TIMING\nBEGIN MODELS\n GWF6 flow.nam flow\nEND MODELS\nBEGIN SOLUTIONGROUP 1\n IMS6 flow.ims flow\nEND SOLUTIONGROUP\n',
        'flow.nam':'BEGIN OPTIONS\n LIST flow.lst\nEND OPTIONS\nBEGIN PACKAGES\n DIS6 flow.dis dis\n OC6 flow.oc oc\nEND PACKAGES\n',
        'flow.tdis':'BEGIN DIMENSIONS\n NPER 1\nEND DIMENSIONS\n',
        'flow.dis':'BEGIN GRIDDATA\n TOP CONSTANT 10\nEND GRIDDATA\n',
        'flow.ims':'BEGIN OPTIONS\n PRINT_OPTION SUMMARY\nEND OPTIONS\nBEGIN NONLINEAR\n OUTER_DVCLOSE 1e-8\nEND NONLINEAR\n',
        'flow.oc':'BEGIN OPTIONS\n HEAD FILEOUT flow.hds\n BUDGET FILEOUT flow.cbc\nEND OPTIONS\nBEGIN PERIOD 1\n SAVE HEAD ALL\nEND PERIOD\n',
    }
    for name,value in files.items(): (root/name).write_text(value)
    return root


def classic_input(root):
    root.mkdir()
    for name,body in {'flow.nam':'LIST 2 flow.lst\nDIS 11 flow.dis\nBAS6 13 flow.bas\nOC 14 flow.oc\nDATA(BINARY) 51 heads.dat REPLACE\nDATA(BINARY) 53 budget.dat REPLACE\n','flow.dis':'1 1 4 1 4 2\n','flow.bas':'FREE\n','flow.oc':'HEAD SAVE UNIT 51\nPERIOD 1 STEP 1\n SAVE HEAD\n'}.items(): (root/name).write_text(body)
    return root


def dummy(tmp_path, body):
    # Python shebang path can contain spaces on a Mac; use a tiny shell launcher.
    script=tmp_path/'dummy_solver.py'; script.write_text('from pathlib import Path\nimport sys,time,os\n'+body+'\n')
    import shlex
    exe=tmp_path/'dummy-solver'; exe.write_text('#!/bin/sh\nexec '+shlex.quote(sys.executable)+' '+shlex.quote(str(script))+' "$@"\n'); exe.chmod(0o755)
    return exe


SUCCESS="""assert Path('mfsim.nam').is_file()
assert 'CSV_OUTER_OUTPUT FILEOUT' in Path('flow.ims').read_text()
assert not Path('flow.hds').exists()
print('Solving step 1',flush=True)
Path('flow.hds').write_bytes(b'new heads')
Path('flow.cbc').write_bytes(b'new budget')
Path('pv-outer-1.csv').write_text('total_inner_iterations,totim,kper,kstp,nouter,inner_iterations,solution_outer_dvmax,solution_outer_dvmax_model,solution_outer_dvmax_package,solution_outer_dvmax_node\\n2,1.0,1,1,1,2,-0.1,1,,1\\n4,1.0,1,1,2,2,1e-9,1,,1\\n')
print('Normal termination of simulation.',flush=True)"""


def test_copy_run_fresh_outputs_and_live_log(tmp_path):
    root=mf6_input(tmp_path/'source'); (root/'flow.hds').write_bytes(b'old heads'); (root/'flow.cbc').write_bytes(b'old budget'); (root/'flow.lst').write_text('old listing')
    exe=dummy(tmp_path,SUCCESS); before=snapshot(root); lines=[]; progress=[]; event=threading.Event()
    r=run(plan(root,exe),work_root=tmp_path/'runs',cancel=event,on_log=lines.append,on_progress=progress.append)
    assert r['status']=='success',r
    assert not event.is_set() and snapshot(root)==before
    assert r['viewer_args']==['--modflow',r['model']]
    assert lines==['Solving step 1','Normal termination of simulation.'] and 'Starting solver' in progress
    assert Path(r['head_outputs'][0]).read_bytes()==b'new heads'
    assert [p['value'] for p in r['diagnostics'][0]['points']]==[.1,1e-9]
    assert Path(r['workdir'],'convergence.png').read_bytes().startswith(b'\x89PNG')
    assert json.loads(Path(r['workdir'],'run.json').read_text())['status']=='success'
    assert 'Solving step 1' in Path(r['workdir'],'solver.log').read_text()


@pytest.mark.parametrize('body',["print('Normal termination of simulation.'); sys.exit(7)","print('Normal termination of simulation.')","Path('flow.hds').write_bytes(b'new'); print('Abnormal termination')","Path('flow.hds').write_bytes(b'new'); print('FAILED TO MEET SOLVER CONVERGENCE CRITERIA'); print('Normal termination')"])
def test_no_open_on_failed_or_stale_run(tmp_path,body):
    root=mf6_input(tmp_path/'source'); (root/'flow.hds').write_bytes(b'old'); before=snapshot(root)
    r=run(plan(root,dummy(tmp_path,body)),work_root=tmp_path/'runs')
    assert r['status']=='failed' and r['viewer_args'] is None and snapshot(root)==before


@pytest.mark.parametrize('reference',['../outside.hds','/tmp/outside.hds','C:\\outside.hds','~/outside.hds'])
def test_reject_external_output(tmp_path,reference):
    root=mf6_input(tmp_path/'source'); (root/'flow.oc').write_text(f'HEAD FILEOUT "{reference}"\n')
    r=run(plan(root,dummy(tmp_path,"raise RuntimeError('must not launch')")),work_root=tmp_path/'runs')
    assert r['status']=='failed' and r['returncode'] is None and 'External' in r['error']


def test_external_input_and_output_alias_rejected(tmp_path):
    root=mf6_input(tmp_path/'source'); (root/'flow.dis').write_text('TOP OPEN/CLOSE ../outside.dat\n')
    with pytest.raises(RunError,match='External'): inspect(root,'mfsim.nam','mf6')
    (root/'flow.dis').write_text('TOP OPEN/CLOSE flow.oc\n'); (root/'flow.oc').write_text('HEAD FILEOUT flow.dis\n')
    with pytest.raises(RunError,match='also used as input'): inspect(root,'mfsim.nam','mf6')


def test_cancel_running_solver(tmp_path, monkeypatch):
    root=mf6_input(tmp_path/'source'); before=snapshot(root); event=threading.Event(); lines=[]
    exe=dummy(tmp_path,"print('started',flush=True)\nwhile True: time.sleep(.1)")
    def log(s):
        lines.append(s)
        if s=='started': event.set()
    t=time.monotonic(); r=run(plan(root,exe),work_root=tmp_path/'runs',cancel=event,on_log=log)
    assert time.monotonic()-t<10 and r['status']=='cancelled' and r['returncode'] is not None and r['viewer_args'] is None and snapshot(root)==before
    assert lines==['started']
    # Reproduce Darwin EPERM on process-group signalling without weakening
    # the existing real process-group escalation test below.
    if os.name == 'posix':
        from pump_viewer.io.runner import engine
        calls=[]
        def denied(pid, sig):
            calls.append(sig)
            raise PermissionError(1, 'Operation not permitted')
        monkeypatch.setattr(engine.os, 'killpg', denied)
        event.clear(); lines.clear()
        r=run(plan(root,exe),work_root=tmp_path/'runs',cancel=event,on_log=log)
        assert r['status']=='cancelled' and r['returncode'] is not None, r
        assert r['viewer_args'] is None and snapshot(root)==before
        assert 'descendant termination could not be verified' in r['cleanup_warning']
        assert calls.count(engine.signal.SIGTERM)==1 and calls.count(engine.signal.SIGKILL)==1
        assert json.loads(Path(r['workdir'],'run.json').read_text())['cleanup_warning']==r['cleanup_warning']


def test_cancel_copy_and_reject_inside_source(tmp_path):
    root=mf6_input(tmp_path/'source'); exe=dummy(tmp_path,'pass'); event=threading.Event(); event.set()
    before=snapshot(root); r=run(plan(root,exe),work_root=tmp_path/'runs',cancel=event)
    assert r['status']=='cancelled' and r['returncode'] is None and snapshot(root)==before
    with pytest.raises(RunError,match='outside'): run(plan(root,exe),work_root=root/'nested')
    assert not (root/'nested').exists()


def test_file_symlinks_are_copied_not_followed_on_write(tmp_path):
    root=mf6_input(tmp_path/'source'); target=tmp_path/'original.hds'; target.write_bytes(b'original'); (root/'flow.hds').symlink_to(target)
    r=run(plan(root,dummy(tmp_path,SUCCESS)),work_root=tmp_path/'runs')
    assert r['status']=='success',r
    assert target.read_bytes()==b'original' and (root/'flow.hds').is_symlink() and not Path(r['head_outputs'][0]).is_symlink()


def test_existing_ims_csv_retained_and_parsed(tmp_path):
    root=mf6_input(tmp_path/'source'); p=root/'flow.ims'; p.write_text(p.read_text().replace(' PRINT_OPTION',' CSV_OUTER_OUTPUT FILEOUT existing.csv\n PRINT_OPTION')); (root/'existing.csv').write_text('stale')
    body=SUCCESS.replace('pv-outer-1.csv','existing.csv').replace("assert not Path('flow.hds').exists()","assert not Path('existing.csv').exists()\nassert Path('flow.ims').read_text().count('CSV_OUTER_OUTPUT')==1")
    r=run(plan(root,dummy(tmp_path,body)),work_root=tmp_path/'runs'); assert r['status']=='success',r
    assert (root/'existing.csv').read_text()=='stale' and r['diagnostics'][0]['name']=='existing.csv'


def test_classic_namefile_and_iteration_diagnostics(tmp_path):
    root=classic_input(tmp_path/'source'); before=snapshot(root)
    body="""assert sys.argv[1:] == ['flow.nam']
Path('heads.dat').write_bytes(b'heads')
Path('budget.dat').write_bytes(b'budget')
Path('flow.lst').write_text(' 31 ITERATIONS FOR TIME STEP 1 IN STRESS PERIOD 1\\n 2 ITERATIONS FOR TIME STEP 2 IN STRESS PERIOD 1\\n')
print('Normal termination of simulation')"""
    r=run(plan(root,dummy(tmp_path,body),pmwin=True),work_root=tmp_path/'runs')
    assert r['status']=='success',r
    assert r['diagnostics']==[dict(name='flow.lst',metric='reported_iterations',points=[dict(kper=1,kstp=1,value=31),dict(kper=1,kstp=2,value=2)])]
    assert r['viewer_args'][0]=='--modflow' and snapshot(root)==before


def test_no_solver_or_no_namefile(tmp_path):
    root=mf6_input(tmp_path/'source')
    with pytest.raises(RunError,match='executable not found'): plan(root,tmp_path/'missing')
    empty=tmp_path/'output-only'; empty.mkdir(); (empty/'heads.dat').write_bytes(b'heads')
    with pytest.raises(RunError,match='NAM'): plan(empty,sys.executable,pmwin=True)


def test_cli_integration(tmp_path,capsys):
    from pump_viewer.cli import main
    root=mf6_input(tmp_path/'source'); exe=dummy(tmp_path,SUCCESS)
    assert main(['run','--modflow',str(root),'--exe',str(exe),'--work-root',str(tmp_path/'runs')])==0
    assert 'Normal termination' in capsys.readouterr().out
    r=json.loads(next((tmp_path/'runs').glob('*/run.json')).read_text()); assert r['status']=='success'


def test_classic_ambiguous_binary_rejected(tmp_path):
    root=classic_input(tmp_path/'source'); nam=root/'flow.nam'; nam.write_text(nam.read_text()+'DATA(BINARY) 88 arbitrary.dat\n'); (root/'arbitrary.dat').write_bytes(b'unknown')
    with pytest.raises(RunError,match='Ambiguous existing binary DATA'): inspect(root,'flow.nam','mf2005')



def test_cancel_escalates_to_process_group(tmp_path):
    root=mf6_input(tmp_path/'source'); event=threading.Event()
    child_code="""import signal,time
from pathlib import Path
signal.signal(signal.SIGTERM,signal.SIG_IGN)
while True:
    with Path('child-marker').open('a') as out: out.write('x')
    time.sleep(.03)
"""
    body=f"""import signal, subprocess
signal.signal(signal.SIGTERM,signal.SIG_IGN)
child = subprocess.Popen([sys.executable,'-c',{child_code!r}])
deadline=time.monotonic()+5
while not Path('child-marker').exists():
    if child.poll() is not None or time.monotonic()>deadline: raise RuntimeError('child did not start')
    time.sleep(.02)
print('started',flush=True)
while True: time.sleep(.1)"""
    watchdog=threading.Timer(12,event.set); watchdog.start()
    try:
        r=run(plan(root,dummy(tmp_path,body)),work_root=tmp_path/'runs',cancel=event,on_log=lambda line:event.set() if line=='started' else None)
    finally: watchdog.cancel()
    assert r['status']=='cancelled' and r['returncode'] is not None
    marker=Path(r['workdir'])/'model'/'child-marker'; size=marker.stat().st_size
    time.sleep(.2); assert marker.stat().st_size==size


def test_frozen_viewer_uses_independent_process(tmp_path,monkeypatch):
    from pump_viewer.io.runner import engine
    calls=[]; monkeypatch.setattr(sys,'frozen',True,raising=False)
    monkeypatch.setattr(engine.subprocess,'Popen',lambda argv,**kw:calls.append((argv,kw)))
    r=dict(status='success',viewer_args=['--modflow','copied.nam'],workdir=str(tmp_path))
    engine.open_results(r)
    assert calls[0][0]==[sys.executable,'--modflow','copied.nam'] and calls[0][1]['env']['PYINSTALLER_RESET_ENVIRONMENT']=='1'
    with pytest.raises(RunError): engine.open_results(dict(status='cancelled',viewer_args=None))


def _mf6():
    exe=shutil.which(os.environ.get('PV_MF6_EXE') or 'mf6')
    if not exe: pytest.skip('mf6 executable not available')
    return pytest.importorskip('flopy'),exe


def test_real_mf6_transient_runner(tmp_path):
    flopy,exe=_mf6(); root=tmp_path/'source'
    path=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_demos.py'; spec=importlib.util.spec_from_file_location('demos14',path); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    sim=mod.build_case(root,'transient',exe); ok,log=sim.run_simulation(silent=True,report=True); assert ok,log
    before=snapshot(root)
    r=run(plan(root,exe),work_root=tmp_path/'runs'); assert r['status']=='success',r
    assert snapshot(root)==before and r['diagnostics'] and len({(p['kper'],p['kstp']) for p in r['diagnostics'][0]['points']})==11
    from pump_viewer.io.modflow import load_modflow_project
    ds=load_modflow_project(r['model'])
    try:
        with flopy.utils.HeadFile(str(root/'transient.hds'),precision='double') as h:
            assert len(ds.heads.time_axis)==11
            assert [p.totim for p in ds.heads.time_axis.points]==h.get_times()
            for i,point in enumerate(ds.heads.time_axis.points): np.testing.assert_array_equal(ds.get_heads(i),h.get_data(totim=point.totim))
    finally: ds.close()


def test_real_mf6_disv_runner(tmp_path):
    _,exe=_mf6(); path=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_gis_demo.py'; spec=importlib.util.spec_from_file_location('gis14',path); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    root=mod.generate(tmp_path/'source',exe,disv=True); before=snapshot(root)
    r=run(plan(root,exe),work_root=tmp_path/'runs'); assert r['status']=='success',r
    assert snapshot(root)==before and r['viewer_args']==['disv','--modflow',r['model'],'--gui'] and r['diagnostics']
    from pump_viewer.io.gis.source import load_map
    data=load_map(r['model'],disv=True,time=1.)
    np.testing.assert_allclose(data.values,[8,7,6,5]*2,atol=1e-7)


def test_real_mf2005_runner(tmp_path):
    exe=shutil.which(os.environ.get('PV_MF2005_EXE') or 'mf2005')
    if not exe: pytest.skip('mf2005 executable not available')
    flopy=pytest.importorskip('flopy'); root=tmp_path/'source'; root.mkdir()
    m=flopy.modflow.Modflow(modelname='flow',model_ws=str(root),version='mf2005',exe_name=exe)
    flopy.modflow.ModflowDis(m,nlay=1,nrow=1,ncol=4,delr=10.,delc=10.,top=10.,botm=0.,nper=1,perlen=1.,nstp=1,steady=True,itmuni=4,lenuni=2)
    flopy.modflow.ModflowBas(m,ibound=np.array([[[-1,1,1,-1]]]),strt=np.array([[[8.,5.,5.,5.]]]))
    flopy.modflow.ModflowLpf(m,hk=1.,laytyp=0,ipakcb=53)
    flopy.modflow.ModflowPcg(m,hclose=1e-8,rclose=1e-6)
    flopy.modflow.ModflowOc(m,stress_period_data={(0,0):['save head','save budget']},compact=True)
    m.write_input(); before=snapshot(root)
    r=run(plan(root,exe),work_root=tmp_path/'runs'); assert r['status']=='success',r
    assert snapshot(root)==before
    from pump_viewer.io.modflow import load_modflow_project
    ds=load_modflow_project(r['model'])
    try: np.testing.assert_allclose(ds.get_heads(0).ravel(),[8,7,6,5],atol=1e-5)
    finally: ds.close()
