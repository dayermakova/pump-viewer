#!/usr/bin/env python3
"""Check the six PNGs and sidecars from the existing 20-frame GWT plume demo."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    ranges = {}
    for t, index in ((50, 9), (100, 19)):
        for name, view in (('map', 'map'), ('block', 'block'), ('section', 'section')):
            path = args.folder / f'{name}-{t}.png'
            if path.stat().st_size <= 1000 or path.read_bytes()[:8] != b'\x89PNG\r\n\x1a\n':
                raise ValueError(f'Invalid PNG: {path}')
            info = json.loads(path.with_suffix('.png.json').read_text(encoding='utf-8'))
            expected = dict(data_mode='concentration', component_id='solute',
                            quantity_units='model units (mass/volume)', totim=t,
                            time_index=index, view=view)
            for k, v in expected.items():
                if info.get(k) != v:
                    raise ValueError(f'{path}: {k}={info.get(k)!r}; expected {v!r}')
            if not any(Path(s).name == 'solute.ucn' for s in info['source_files']):
                raise ValueError(f'{path}: missing UCN provenance')
            lo, hi = info['color_range']
            if not (-1e30 < lo <= hi < 1e30):
                raise ValueError(f'{path}: invalid colour range')
            if name in ranges and ranges[name] != info['color_range']:
                raise ValueError(f'{path}: fixed colour range changed between saved times')
            ranges[name] = info['color_range']
            print(f'PASS {path.name} | TOTIM {t} | frame {index} | range {lo:g}..{hi:g}')
    print('PASS: 6 PNG + 6 JSON, correct saved transport time and fixed scales.')
    print('Visual inspection still required.')


if __name__ == '__main__':
    main()
