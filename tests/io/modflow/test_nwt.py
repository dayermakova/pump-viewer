from pump_viewer.io.modflow import load_modflow_project


def test_nwt_upw_marker_and_layer_type(synthetic):
    model = load_modflow_project(synthetic('mfnwt'))
    try:
        assert model.metadata.source_format == 'mfnwt'
        assert 'UPW.LAYTYP=[1]' in model.metadata.geometry_provenance['layer_type']
        assert model.metadata.hdry == -777.
        assert model.get_heads(1)[0, 0, 1] == -777.
    finally:
        model.close()
