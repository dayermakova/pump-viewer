#!/usr/bin/env python3
"""Verify a local macOS 0.10.0 beta bundle using the solved MVP demo cases."""
import argparse
import json
import math
import os
from pathlib import Path
import plistlib
import subprocess
import sys


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--demos', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == 'darwin', 'Run on the target Mac')
    app = args.app.resolve()
    demo = args.demos.resolve()
    out = args.output.resolve()
    require(not out.exists(), 'Choose a new output directory')
    exe = app / 'Contents/MacOS/PumpViewer'
    with (app / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    for key in ('CFBundleShortVersionString', 'CFBundleVersion'):
        require(info.get(key) == '0.10.0', f'Incorrect {key}: {info.get(key)}')
    require(info.get('PumpViewerReleaseChannel') == 'beta', 'Incorrect release channel')
    require(info.get('CFBundleIdentifier') == 'me.dayermakova.pumpviewer', 'Incorrect bundle ID')
    require(info.get('LSMinimumSystemVersion') == '26.0', 'Incorrect minimum macOS')
    for key in ('LSBackgroundOnly', 'LSUIElement'):
        require(info.get(key, False) is False, f'Unexpected {key}')
    subprocess.run(['codesign', '--verify', '--deep', '--strict', '--verbose=2', str(app)], check=True)
    arch = subprocess.check_output(['lipo', '-archs', str(exe)], text=True).strip()
    require(arch == 'arm64', f'Expected arm64, got {arch}')
    signature = subprocess.run(['codesign', '-dv', '--verbose=4', str(app)], capture_output=True, text=True, check=True)
    require('Signature=adhoc' in signature.stderr, 'Expected ad-hoc signature')
    for rel in ('twri/mfsim.nam', 'transient/mfsim.nam', 'transient/baseline.npz'):
        require((demo / rel).is_file(), f'Missing demo: {rel}')
    out.mkdir(parents=True)
    (out / 'signature.txt').write_text(signature.stderr)
    env = os.environ.copy()
    # Use the Mac's native Qt platform in the logged-in graphical session.
    env.pop('QT_QPA_PLATFORM', None)
    env.pop('QT_PLUGIN_PATH', None)
    env.pop('QT_QPA_PLATFORM_PLUGIN_PATH', None)

    def run(label, *argv):
        proc = subprocess.run([str(exe), *map(str, argv)], capture_output=True,
                              text=True, errors='replace', env=env, timeout=300)
        (out / f'{label}.stdout.txt').write_text(proc.stdout)
        (out / f'{label}.stderr.txt').write_text(proc.stderr)
        require(proc.returncode == 0, f'{label}: exit {proc.returncode}; see {out}')
        print(f'PASS {label}', flush=True)
        return proc.stdout

    require(run('version', '--version').strip() == 'pump-viewer 0.10.0 beta', 'Incorrect frozen CLI version')
    require('--modflow' in run('help', '--help'), 'MF6 CLI option missing')
    baseline = demo / 'transient/baseline.npz'
    for case, totim, row, expected in [('twri', 86400, 8, 4.45990333824), ('transient', 11, 5, 300.0)]:
        base = ['--modflow', demo / case / 'mfsim.nam', '--totim', str(totim)]
        run(case + '-stats', *base, '--section-row', row, '--section-stats')
        csv = out / f'{case}-budget.csv'
        run(case + '-budget', *base, '--export-budget-csv', csv)
        data = json.loads(Path(str(csv) + '.json').read_text())
        require(data['scope'] == 'domain' and data['source_kind'] == 'cbc', 'Unexpected budget scope/source')
        require(math.isclose(float(data['totim']), totim), 'Unexpected saved budget time')
        for key in ('inflow', 'outflow'):
            require(math.isclose(data['totals'][key], expected, rel_tol=2e-4, abs_tol=1e-6), f'{case}: budget {key} mismatch')
        require(not {'FLOW-JA-FACE', 'DATA-SPDIS', 'DATA-SAT'} & {t['name'] for t in data['terms']}, 'Internal/diagnostic flow counted')
        for mode in ('head', 'drawdown') if case == 'transient' else ('head',):
            mode_args = ['--mode', mode] + (['--baseline', baseline] if mode == 'drawdown' else [])
            for view in ('map', '3d', 'section'):
                label = f'{case}-{mode}-{view}'
                png = out / (label + '.png')
                extra = ['--section-row', row] if view == 'section' else []
                run(label, *base, *mode_args, *extra, '--export-' + view, png)
                require(png.is_file() and png.stat().st_size > 100 and png.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', f'Invalid PNG: {png}')
                require(Path(str(png) + '.json').is_file(), f'Missing JSON: {png}')
    print('PASS frozen CLI, numerical budget smoke and nine PNG exports. Inspect images and native GUI manually.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
