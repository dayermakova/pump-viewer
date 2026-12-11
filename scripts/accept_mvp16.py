#!/usr/bin/env python3
"""Run independent acceptance stages; never count an unavailable solver as PASS."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def has_git_checkout(root):
    """Only a checkout rooted here can attest its own Git index."""
    marker = Path(root) / ".git"
    return marker.exists() or marker.is_symlink()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--pmwin', type=Path)
    p.add_argument('--app', type=Path)
    p.add_argument('--require-mf6', action='store_true')
    p.add_argument('--require-mp7', action='store_true')
    p.add_argument('--require-app', action='store_true')
    a = p.parse_args(); out = a.output.resolve(); out.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy(); env.setdefault('QT_QPA_PLATFORM', 'cocoa' if sys.platform == 'darwin' else 'offscreen')
    for i in range(6,16): env[f'PV_MVP{i:02}_SKIP_FULL'] = '1'
    # Do not let a caller's old skip flags accidentally reduce this gate.
    env['PV_MVP14_SKIP_PREVIOUS'] = '0'; env['PV_DISV_SKIP_3D'] = '0'
    env['PV_MVP11_STRICT_BENCH'] = '1'
    for key in ('PV_MVP12_WORK','PV_MVP13_WORK','PV_MVP14_WORK'):
        env.pop(key, None)
    if env.get('PV_MVP12_REQUIRE_GIS') == '1':
        require_gis = True
    else: require_gis = False
    rows = []
    def record(name, status, **kw):
        rows.append(dict(stage=name, status=status, **kw))
        print(f'{name}: {status}' + (f" — {kw['reason']}" if kw.get('reason') else ''), flush=True)
    def stage(name, cmd):
        log = out / (name + '.log'); start = time.monotonic()
        print(f'RUN {name}: {cmd}', flush=True)
        with log.open('w') as stream:
            try:
                r = subprocess.run(list(map(str, cmd)), cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=3600)
                code = r.returncode
            except subprocess.TimeoutExpired: code = 124
            except OSError as exc: stream.write(str(exc)); code = 127
        text = log.read_text(errors='replace')
        summaries = [line.strip() for line in text.splitlines() if re.search(r'\b\d+ (?:passed|failed|skipped)\b', line)]
        record(name, 'PASS' if code == 0 else 'FAIL', exit=code, seconds=round(time.monotonic()-start,2), log=log.name, pytest=summaries[-1:] or [])
        return code == 0
    def solver(var, *names):
        value = env.get(var) or next((p for n in names if (p:=shutil.which(n))), '')
        resolved = shutil.which(value) if value else None
        if resolved: env[var] = str(Path(resolved).resolve())
        else: env.pop(var, None)
        return bool(resolved)
    mf = solver('PV_MF6_EXE','mf6'); mp = solver('PV_MP7_EXE','mp7','mpath7'); mf2005 = solver('PV_MF2005_EXE','mf2005')
    record('external-mf6','PASS' if mf else ('FAIL' if a.require_mf6 else 'SKIP'))
    record('external-mp7','PASS' if mf and mp else ('FAIL' if a.require_mp7 else 'SKIP'))
    record('external-mf2005','PASS' if mf2005 else 'SKIP')
    py = [sys.executable]; cli = py + ['-m','pump_viewer']
    if has_git_checkout(ROOT):
        stage('source-policy', py+['scripts/verify_public_release.py'])
    else:
        record('source-policy', 'SKIP', reason='No .git at source root; Git index policy not verified. Run in the original checkout before release.')
    if require_gis: stage('GIS-dependencies', py+['-c','import shapefile, pyproj, rasterio'])
    stage('MVP01-05-tests',py+['-m','pytest','-q','-rs','tests/io/mf6/test_mvp.py','tests/io/mf6/test_gwt.py','tests/io/mf6/test_mvp05.py','tests/ui/test_mvp05_gui.py','tests/io/mt3dms'])
    if mf:
        models = out/'early-models'; plume = out/'plume'; exports=out/'gwt-exports'; exports.mkdir()
        if stage('MVP01-03-demos',py+['scripts/generate_mf6_demos.py','--output',models,'--mf6',env['PV_MF6_EXE']]):
            for case in ('twri','transient'): stage('MVP01-03-'+case,py+['scripts/check_mf6_demo.py',models/case/'mfsim.nam'])
        if stage('MVP04-plume',py+['scripts/generate_mf6_gwt_demo.py','--output',plume,'--mf6',env['PV_MF6_EXE']]):
            for t in (50,100):
                stage(f'MVP05-export-{t}',cli+['--modflow',plume/'mfsim.nam','--data','concentration','--component','solute','--totim',t,'--layer',1,'--export-map',exports/f'map-{t}.png','--export-3d',exports/f'block-{t}.png','--section-row',6,'--export-section',exports/f'section-{t}.png'])
            stage('MVP05-export-check',py+['scripts/check_mf6_gwt_exports.py',exports])
    else: record('MVP01-05-real-demos','SKIP',reason='mf6 unavailable')
    for n in range(6,12):
        name=f'MVP{n:02}'
        if n<10 and not mf: record(name,'SKIP',reason='real solver acceptance; unit coverage in full pytest'); continue
        stage(name,['bash',f'scripts/run_mvp{n:02}_checks.sh'])
    stage('MVP12-15' + ('' if mf else '-synthetic'),['bash','scripts/run_mvp15_checks.sh']+([a.pmwin.resolve()] if a.pmwin else []))
    if not mf: record('MVP12-15-real-demos','SKIP',reason='mf6 unavailable')
    if not a.pmwin: record('real-external-project','SKIP',reason='--pmwin not supplied')
    stage('GUI-regression',py+['-m','pytest','-q','-rs','tests/ui'])
    stage('GUI-dialogs',cli+['release-smoke','--windows','--output',out/'source-windows'/'smoke.json'])
    fixture=out/'fixture'
    if stage('GUI-fixture',py+['build/make_ci_fixture.py','--directory',fixture]):
        info=json.loads((fixture/'fixture-info.json').read_text()); stage('GUI-main',cli+['--pmwin',info['pmwin'],'--baseline',info['baseline'],'--gui-smoke',out/'main-window.json','--gui-smoke-no-export','--gui-smoke-dialogs'])
        stage('GUI-concentration',cli+['--pmwin',info['pmwin_with_extras'],'--data','concentration','--totim',12,'--gui-smoke',out/'concentration-window.json','--gui-smoke-no-export'])
    stage('MVP16-tests',py+['-m','pytest','-q','-rs','tests/test_release_stabilization.py'])
    stage('full-pytest',py+['-m','pytest','-q','-rs'])
    if a.app:
        stage('frozen-app',py+['scripts/verify_mvp16_app.py','--app',a.app.resolve(),'--output',out/'frozen']+(['--require-gis'] if require_gis else []))
    else: record('frozen-app','FAIL' if a.require_app else 'SKIP',reason='--app not supplied')
    (out/'summary.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    table='| Stage | Status | Pytest | Log | Reason |\n|---|---|---|---|---|\n'+''.join(f"| {r['stage']} | {r['status']} | {'; '.join(r.get('pytest',[])).replace('|','/')} | {r.get('log','—')} | {r.get('reason','—')} |\n" for r in rows)
    (out/'summary.md').write_text(table,encoding='utf-8'); print(table); print('Evidence:',out)
    return int(any(r['status']=='FAIL' for r in rows))

if __name__=='__main__': raise SystemExit(main())
