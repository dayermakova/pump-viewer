"""Stabilisation regressions; no external solver required."""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import types

from pump_viewer import release_smoke

ROOT=Path(__file__).resolve().parents[1]


def test_all_acceptance_scripts_bash_syntax_and_guarded_arrays():
    scripts=sorted((ROOT/'scripts').glob('run_mvp*_checks.sh'))
    assert len(scripts)==11
    for p in scripts:
        subprocess.run(['bash','-n',str(p)],check=True)
        text=p.read_text()
        # Strip only the safe nounset-compatible idiom; any remaining array
        # expansion in the scripts must be reviewed rather than silently accepted.
        text=re.sub(r'\$\{(\w+)\[@\]\+"\$\{\1\[@\]\}"\}', '', text)
        assert not re.search(r'\$\{\w+\[@\]\}',text),p
        assert not re.search(r'\b(?:mapfile|readarray)\b|declare\s+-A\b',text),p


def test_guarded_empty_and_nonempty_arrays_preserve_arguments():
    command=r'''set -eu
args=()
check() { test "$#" -eq 0; }
check ${args[@]+"${args[@]}"}
args=("with spaces" "" "*.png")
check2() { test "$#" -eq 3 && test "$1" = 'with spaces' && test -z "$2" && test "$3" = '*.png'; }
check2 ${args[@]+"${args[@]}"}
'''
    subprocess.run(['bash','-c',command],check=True)


def test_release_smoke_reports_required_and_optional_imports(monkeypatch,tmp_path):
    spec=importlib.util.spec_from_file_location('accept_mvp16',ROOT/'scripts/accept_mvp16.py')
    accept=importlib.util.module_from_spec(spec); spec.loader.exec_module(accept)
    checkout=tmp_path/'checkout'; checkout.mkdir()
    assert not accept.has_git_checkout(checkout)
    (checkout/'.git').write_text('gitdir: broken-on-purpose')
    assert accept.has_git_checkout(checkout)  # malformed checkout must FAIL, not SKIP
    def importer(name):
        if name in ('shapefile','pyproj','rasterio'):
            raise ModuleNotFoundError(name,name=name)
        return types.SimpleNamespace()
    monkeypatch.setattr(release_smoke.importlib,'import_module',importer)
    out=tmp_path/'smoke.json'
    assert release_smoke.main(['--output',str(out)])==0
    r=json.loads(out.read_text()); assert r['result']=='PASS' and r['steps']['pyproj']['status']=='SKIP'
    assert release_smoke.main(['--output',str(out),'--require-gis'])==1
    assert json.loads(out.read_text())['steps']['pyproj']['status']=='FAIL'
    assert release_smoke.main(['--output',str(out),'--require-frozen'])==1


def test_release_smoke_missing_core_import_fails(monkeypatch,tmp_path):
    def importer(name):
        if name=='pump_viewer.report_cli': raise ImportError('broken module')
        return types.SimpleNamespace()
    monkeypatch.setattr(release_smoke.importlib,'import_module',importer)
    out=tmp_path/'smoke.json'
    assert release_smoke.main(['--output',str(out)])==1
    r=json.loads(out.read_text()); assert r['steps']['pump_viewer.report_cli']['status']=='FAIL' and r['result']=='FAIL'
