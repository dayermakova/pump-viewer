"""Independent documented-format binary writer: never imports production parser."""
import struct
import numpy as np
import pytest


@pytest.fixture
def write_heads(tmp_path):
    def write(records, *, precision='single', endian='<', markers='none', filename='heads.bin'):
        prefix = 'f' if precision == 'single' else 'd'
        header = struct.Struct(endian + f'ii{prefix}{prefix}16siii')
        marker = struct.Struct(endian + 'i')
        value_dtype = np.dtype(endian + ('f4' if precision == 'single' else 'f8'))
        path = tmp_path / filename
        with path.open('wb') as target:
            for entry in records:
                array = np.asarray(entry['data'], dtype=value_dtype)
                if array.ndim != 2:
                    raise ValueError('fixture requires 2D values')
                nrow, ncol = array.shape
                label = entry.get('text', 'HEAD').encode('ascii').ljust(16, b' ')
                h = header.pack(entry.get('kstp', 1), entry.get('kper', 1),
                                entry.get('pertim', 1.), entry.get('totim', 1.),
                                label, ncol, nrow, entry.get('ilay', 1))
                d = array.tobytes(order='C')
                if markers == 'none':
                    target.write(h + d)
                elif markers == 'combined':
                    target.write(marker.pack(len(h) + len(d)) + h + d + marker.pack(len(h) + len(d)))
                elif markers == 'split':
                    target.write(marker.pack(len(h)) + h + marker.pack(len(h)))
                    target.write(marker.pack(len(d)) + d + marker.pack(len(d)))
                else:
                    raise ValueError(markers)
        return path
    return write


@pytest.fixture
def records():
    return [dict(ilay=k + 1, data=np.array([[k + 0.5, k + 1.5, k + 2.5],
                                            [k + 3.5, k + 4.5, k + 5.5]])) for k in range(3)]
"""Synthetic MODFLOW models and standard binary heads; no solver required."""
import numpy as np
import pytest


@pytest.fixture
def synthetic(tmp_path):
    flopy = pytest.importorskip('flopy', minversion='3.12.0')
    from flopy.utils.binaryfile import BinaryHeader
    def make(version='mf2005', *, nlay=1, lenuni=2, itmuni=4, laycbd=0, external=False):
        folder = tmp_path / version
        folder.mkdir(exist_ok=True)
        m = flopy.modflow.Modflow(modelname='fixture', model_ws=str(folder), version=version)
        if laycbd:
            # FloPy/MODFLOW require LAYCBD[-1] == 0.  A single-layer model
            # with laycbd=1 is not a valid quasi-3D fixture: FloPy normalizes
            # the last layer to zero.  Use two aquifer layers and a confining
            # bed after layer 0, with a separate BOTM plane for that bed.
            nlay = max(nlay, 2)
            laycbd_flags = [1] + [0] * (nlay - 1)
            botm = np.asarray([20., 17.] + [15. - 5*k for k in range(nlay - 1)])
        else:
            laycbd_flags = [0] * nlay
            botm = np.asarray([20. - 5*k for k in range(nlay)])
        flopy.modflow.ModflowDis(m, nlay=nlay, nrow=2, ncol=3, nper=2,
            delr=[10., 20., 30.], delc=[4., 8.], top=30.,
            botm=botm,
            laycbd=laycbd_flags, lenuni=lenuni, itmuni=itmuni,
            perlen=[1., 1.], nstp=[1, 1], steady=[True, False])
        ibound = np.ones((nlay, 2, 3), dtype=int)
        ibound[0, 0, 0] = -1
        ibound[0, 1, 2] = 0
        flopy.modflow.ModflowBas(m, ibound=ibound, strt=25., hnoflo=-888.)
        if version == 'mfnwt':
            flopy.modflow.ModflowUpw(m, laytyp=1, hdry=-777.)
            flopy.modflow.ModflowNwt(m)
        else:
            flopy.modflow.ModflowLpf(m, laytyp=1, hdry=-777.)
            flopy.modflow.ModflowPcg(m)
        flopy.modflow.ModflowOc(m, stress_period_data={(0, 0): ['save head'], (1, 0): ['save head']},
                                 compact=True, ihedfm=0, unitnumber=[14, 51, 52, 53, 0])
        if external:
            m.external_path = 'external'
        m.write_input()
        heads = folder / 'fixture.hds'
        with heads.open('wb') as stream:
            for kper in (1, 2):
                for layer in range(1, nlay + 1):
                    header = BinaryHeader.create(bintype='head', precision='single',
                        kstp=1, kper=kper, pertim=1., totim=1., text='HEAD',
                        ncol=3, nrow=2, ilay=layer)
                    stream.write(header.tobytes())
                    arr = np.full((2, 3), 25. - kper, dtype='<f4')
                    arr[0, 1] = -777.
                    stream.write(arr.tobytes())
        return folder / 'fixture.nam'
    return make
