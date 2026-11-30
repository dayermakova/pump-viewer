"""Standalone CPU-only map export; no MainWindow or VTK context."""
import os
import sys
import numpy as np
from .model import open_scenario,open_modflow_scenario
from pump_viewer.io.budget import BudgetProject
from pump_viewer.analysis.particles import load_natural, calculate_scenarios
from pump_viewer.analysis.drawdown import DrawdownService
from pump_viewer.io.pmwin.porosity import DEFAULT_POROSITY


def resolve_porosity(dataset, override=None):
    """User override > verified project porosity > Assumed default 0.25 (auditable label)."""
    from pump_viewer.io.pmwin.porosity import effective_porosity
    if override is not None:
        return override, 'command-line override'
    field = dataset.metadata.effective_porosity
    if field is not None:
        ibound = getattr(getattr(dataset, 'boundaries', None), 'ibound', None)
        if ibound is None:
            ibound = np.ones(np.shape(field), dtype=int)
        values, _origin, label = effective_porosity(field, ibound,
                                                   field_source=dataset.metadata.porosity_source)
        if np.ndim(values) != 0 and np.all(_origin != 2):
            return field, dataset.metadata.porosity_source or 'project effective porosity'   # unchanged source
        return values, label
    return DEFAULT_POROSITY, 'assumed default; no readable project porosity found'


def run(args):
    from pump_viewer.cli import _time_index
    pump,base,mapping=(open_scenario(args.pmwin,args.baseline) if args.pmwin else open_modflow_scenario(args.modflow,args.baseline))
    natural=None
    try:
        index=_time_index(pump.heads.time_axis,args.totim)
        if args.layer>pump.grid.nlay: raise ValueError('Background layer outside grid')
        project=BudgetProject.from_dataset(pump)
        if args.particle_natural: natural=load_natural(pump,args.particle_natural)
        override = args.particle_porosity
        if getattr(args, 'particle_porosity_file', None):
            from pathlib import Path
            from pump_viewer.io.pmwin.porosity import _read_text, effective_porosity
            raw = _read_text(Path(args.particle_porosity_file), pump.grid.shape)
            override, _o, _l = effective_porosity(None, pump.boundaries.ibound, override=raw)
        porosity, porosity_origin = resolve_porosity(pump, override)
        if getattr(args, 'particle_porosity_file', None):
            porosity_origin = f'User override: spatial field {os.path.basename(args.particle_porosity_file)}'
        results=calculate_scenarios(pump,project,index,natural=natural,scenario=args.particle_scenario,
            layers=tuple(k-1 for k in (args.particle_layers or [args.layer])),direction=args.particle_direction,
            seed_rule=args.particle_seeds,click=tuple(k-1 for k in args.particle_cell) if args.particle_cell else None,
            porosity=porosity)
        for result in results:
            result.metadata['porosity_origin'] = porosity_origin
        background_values = background_valid = None
        if args.mode == 'drawdown':
            if base is None:
                raise ValueError('Drawdown particle background requires --baseline')
            drawdown = DrawdownService().calculate(pump, base, mapping, index)
            background_values = np.ma.getdata(drawdown)
            background_valid = ~np.ma.getmaskarray(drawdown)
        os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
        from PySide6.QtWidgets import QApplication
        from .particle_view import export_particles
        app=QApplication.instance() or QApplication(sys.argv[:1])
        export_particles(args.export_particles,pump,results,args.layer-1,
            background_mode=args.mode, background_values=background_values, background_valid=background_valid)
        return 0
    finally:
        if natural: natural[0].close()
        if base: base.close()
        pump.close()
