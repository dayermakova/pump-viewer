import numpy as np
import pytest
from pump_viewer.analysis import DrawdownService, BaselineMapping, validate_pair


@pytest.mark.parametrize('change', ['steps', 'top', 'botm', 'origin', 'rotation',
    'row_orientation', 'length', 'time', 'ibound'])
def test_reject_incompatible_geometries_and_units(make_dataset, change):
    source = np.full((1,1,2,3), 150.)
    p = make_dataset(source)
    b = make_dataset(source)
    if change == 'steps': b.grid.delr[0] += 1
    if change == 'top': b.grid.top[0,0] += 1
    if change == 'botm': b.grid.botm[0,0,0] += 1
    if change == 'origin': b.transform.x_origin += 1
    if change == 'rotation': b.transform.rotation_deg += 1
    if change == 'row_orientation': b.transform.row_zero_north = False
    if change == 'length': b.metadata.length_unit = 'feet'
    if change == 'time':
        from pump_viewer.core import TimeUnit
        b.metadata.time_unit = TimeUnit.HOURS
    if change == 'ibound': b.boundaries.ibound[0,0,0] = -1
    report = validate_pair(p, b)
    assert not report.ok, change
    assert report.violations
    with pytest.raises(ValueError):
        DrawdownService().calculate(p, b, BaselineMapping({0:0}), 0)


def test_grid_shape_mismatch(make_dataset):
    assert not validate_pair(make_dataset(np.ones((1,1,2,3))),
                             make_dataset(np.ones((1,2,2,3)))).ok


def test_reject_strt_marked_not_baseline(make_dataset):
    frames = np.array([[[[136.21388244628906]]]])
    p = make_dataset(frames)
    b = make_dataset(np.zeros_like(frames), provenance={'head_scenario':'strt-not-baseline'})
    assert not validate_pair(p, b).ok
    with pytest.raises(ValueError):
        DrawdownService().calculate(p, b, BaselineMapping({0:0}), 0)


def test_plausibility_check_rejects_all_zero_background(make_dataset):
    p = make_dataset(np.array([[[[136.]]]]))
    b = make_dataset(np.array([[[[0.]]]]))
    assert validate_pair(p, b).ok  # zero alone is not a universal invalid marker
    assert not DrawdownService(plausibility_check=True).validate_pair(p,b).ok


def test_marker_unknown_is_warned_not_guessed(make_dataset):
    p = make_dataset(np.array([[[[-9999.]]]]), hdry=None, hnoflo=None)
    b = make_dataset(np.array([[[[150.]]]]))
    report = validate_pair(p,b)
    assert report.ok
    assert any('unknown' in w for w in report.warnings)


def test_no_jointly_valid_cells_rejected(make_dataset):
    p = make_dataset(np.array([[[[-1e30]]]]))
    b = make_dataset(np.array([[[[150.]]]]))
    assert not validate_pair(p, b).ok
