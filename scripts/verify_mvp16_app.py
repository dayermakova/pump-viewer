#!/usr/bin/env python3
"""Check a locally built, ad-hoc-signed macOS candidate without publishing it."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--app',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    p.add_argument('--require-gis',action='store_true'); a=p.parse_args()
    if sys.platform!='darwin': p.error('requires native macOS')
    app=a.app.resolve(); out=a.output.resolve(); out.mkdir(parents=True,exist_ok=False)
    exe=app/'Contents/MacOS/PumpViewer'
    info=plistlib.loads((app/'Contents/Info.plist').read_bytes())
    if any(info.get(k)!=v for k,v in {'CFBundleShortVersionString':'0.10.0','CFBundleVersion':'0.10.0','PumpViewerReleaseChannel':'beta','CFBundleIdentifier':'me.dayermakova.pumpviewer','LSMinimumSystemVersion':'26.0'}.items()): raise RuntimeError('Incorrect bundle metadata')
    if info.get('LSBackgroundOnly',False) or info.get('LSUIElement',False): raise RuntimeError('Expected foreground app')
    env=os.environ.copy(); env.pop('QT_QPA_PLATFORM',None); env.pop('QT_PLUGIN_PATH',None); env.pop('QT_QPA_PLATFORM_PLUGIN_PATH',None)
    def run(label,*cmd):
        r=subprocess.run(list(map(str,cmd)),env=env,capture_output=True,text=True,errors='replace',timeout=300,cwd=out)
        (out/(label+'.log')).write_text(r.stdout+'\n'+r.stderr,encoding='utf-8')
        if r.returncode: raise RuntimeError(f'{label}: exit {r.returncode}')
        return r.stdout+r.stderr
    run('codesign-verify','codesign','--verify','--deep','--strict','--verbose=2',app)
    if 'Signature=adhoc' not in run('signature','codesign','-dv','--verbose=4',app): raise RuntimeError('Expected ad-hoc signature')
    if run('architecture','lipo','-archs',exe).strip()!='arm64': raise RuntimeError('Expected arm64')
    if 'pump-viewer 0.10.0 beta' not in run('version',exe,'--version'): raise RuntimeError('Wrong CLI version')
    run('imports',exe,'release-smoke','--require-frozen','--windows','--output',out/'windows'/'smoke.json',*(['--require-gis'] if a.require_gis else []))
    for command in ('compare','calibrate','zonebudget','disv','modpath','benchmark','contours','gis-export','report','run','diagnose'):
        run('help-'+command,exe,command,'--help')
    run('fixture',sys.executable,ROOT/'build/make_ci_fixture.py','--directory',out/'fixture')
    f=json.loads((out/'fixture/fixture-info.json').read_text()); project=f['pmwin']
    run('main-window',exe,'--pmwin',project,'--baseline',f['baseline'],'--gui-smoke',out/'main-window.json','--gui-smoke-no-export','--gui-smoke-dialogs')
    run('concentration-window',exe,'--pmwin',f['pmwin_with_extras'],'--data','concentration','--totim','12','--gui-smoke',out/'concentration-window.json','--gui-smoke-no-export')
    conc=json.loads((out/'concentration-window.json').read_text()); assert conc['result']=='PASS' and conc['frozen'] and conc['qt_platform']=='cocoa',conc
    smoke=json.loads((out/'main-window.json').read_text()); assert smoke['result']=='PASS' and smoke['frozen'] and smoke['qt_platform']=='cocoa',smoke
    dialogs=json.loads((out/'windows/smoke.json').read_text()); assert dialogs['result']=='PASS' and dialogs['qt_platform']=='cocoa',dialogs
    run('diagnostics',exe,'diagnose','--pmwin',project,'--totim','12','--output',out/'diagnostics.json','--map',out/'diagnostics.png')
    run('report',exe,'report','--pmwin',project,'--totim','12','--output',out/'report.pdf')
    run('contours',exe,'contours','--pmwin',project,'--totim','12','--export',out/'contours')
    assert (out/'report.pdf').read_bytes().startswith(b'%PDF-')
    assert (out/'diagnostics.png').read_bytes().startswith(b'\x89PNG')
    print('PASS: arm64 ad-hoc bundle, frozen imports, native main/concentration windows + new dialogs and animation/progress, PMWIN diagnostics/report/contours')
    return 0

if __name__=='__main__': raise SystemExit(main())
