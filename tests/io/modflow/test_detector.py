from pathlib import Path
import pytest
from pump_viewer.io.modflow import ModelFormatDetector, LegacyModflowError


def test_detector_signatures(tmp_path):
    p = tmp_path / 'case.nam'
    p.write_text('DIS 11 dis.dat\nBAS6 12 bas.dat\nLPF 13 lpf.dat\nOC 14 oc.dat\n')
    assert ModelFormatDetector().detect(tmp_path).variant == 'mf2005'
    p.write_text('DIS 11 dis.dat\nBAS6 12 bas.dat\nUPW 13 upw.dat\nNWT 15 nwt.dat\nOC 14 oc.dat\n')
    assert ModelFormatDetector().detect(p).variant == 'mfnwt'
    p.write_text('BAS5 12 bas.dat\n')
    (tmp_path / 'discret.dat').touch()
    assert ModelFormatDetector().detect(p).variant == 'pmwin'


@pytest.mark.parametrize('content', [
    'BAS6 12 bas.dat\nLPF 13 lpf.dat\nOC 14 oc.dat',
    'DIS 11 dis.dat\nBAS6 12 bas.dat\nUPW 13 upw.dat\nOC 14 oc.dat',
    'DIS 11 dis.dat\nBAS6 12 bas.dat\nLPF 13 lpf.dat\nNWT 15 nwt.dat\nOC 14 oc.dat',
    'DIS 11 dis.dat\nBAS6 12 bas.dat\nLPF 11 lpf.dat\nOC 14 oc.dat',
])
def test_invalid_nam(tmp_path, content):
    p = tmp_path / 'case.nam'
    p.write_text(content)
    with pytest.raises(LegacyModflowError):
        ModelFormatDetector().detect(p)


def test_multiple_or_missing_nam(tmp_path):
    with pytest.raises(LegacyModflowError):
        ModelFormatDetector().detect(tmp_path)
    (tmp_path / 'a.nam').touch()
    (tmp_path / 'b.nam').touch()
    with pytest.raises(LegacyModflowError, match='specify'):
        ModelFormatDetector().detect(tmp_path)
