"""Pure CSV and export metadata, independent of Qt."""
import csv
import json
from pathlib import Path
import numpy as np

def _clean_zero(value):
    """Canonicalise exact signed zero only; keep small nonzero residuals."""
    return 0.0 if value == 0 else value


def _num(value):
    return '—' if value is None else f'{_clean_zero(value):.6g}'


def format_discrepancy(value):
    """Human-readable balance discrepancy; retain the raw value in metadata.

    Sub-hundredth-percent residuals are below the useful display precision and
    are shown as an absolute bound rather than scientific notation or '-0'.
    """
    if value is None:
        return '—'
    number = float(value)
    if not np.isfinite(number):
        return '—'
    if number == 0:
        return '0,00 %'
    if abs(number) < 0.01:
        return '<0,01 %'
    return f'{number:.2f}'.replace('.', ',') + ' %'


def source_kind(project, record):
    if project.listing is not None and record.source == str(project.listing.path):
        return 'listing'
    if project.cbc is not None and record.source == str(project.cbc.path):
        return 'cbc'
    return 'unknown'


SOURCE_NOTE = ('Entire domain: listing takes precedence; layers and zones: CBC. '
               'For CONSTANT HEAD, full CBC stores net cell flows; '
               'gross inflow and outflow may differ from the listing. '
               'Net flow is not adjusted.')


def _unit(project,kind):
    length='m³' if (project.length_unit or '').startswith('metres') else 'L³ (length unspecified)'
    t={'days':'day','seconds':'s','minutes':'min','hours':'h','years':'year'}.get(getattr(project.time_unit,'value',project.time_unit),'T')
    return length+'/'+t if kind=='rate' else length


def selection(project,key,scope='domain',number=None,kind='rate'):
    record=project.record(key,scope,number,cumulative=kind!='rate',period=kind=='period')
    terms=record.rates if kind=='rate' else record.volumes
    totals=record.rate_totals if kind=='rate' else record.volume_totals
    if terms is None or totals is None: raise ValueError('Incomplete step/DELT series for volume calculation')
    return record,terms,totals


def metadata(project,record,terms,totals,scope,number,kind,view):
    return dict(view='budget',presentation=view, kstp=record.kstp+1,kper=record.kper+1,totim=_clean_zero(record.totim),
        scope=scope,layer=number+1 if scope=='layer' else None,zone=number if scope=='zone' else None,
        quantity=kind,units=_unit(project,kind),length_unit=project.length_unit,time_unit=getattr(project.time_unit,'value',project.time_unit),
        source=record.source,source_kind=source_kind(project,record),
        source_note=SOURCE_NOTE if project.listing is not None and project.cbc is not None else None,listing=str(project.listing_path) if project.listing_path else None,
        cbc=str(project.cbc_path) if project.cbc_path else None,layer_available=project.cbc is not None and not getattr(project.cbc, "domain_only", False),
        zone_available=project.cbc is not None and project.zones is not None and bool(np.any(project.zones>0)),zone_source=project.zone_source,
        terms=[dict(name=t.name,inflow=_clean_zero(t.inflow),outflow=_clean_zero(t.outflow)) for t in terms],
        totals=dict(inflow=_clean_zero(totals[0]),outflow=_clean_zero(totals[1]),difference=_clean_zero(totals[2]),percent_discrepancy=_clean_zero(totals[3])),warnings=project.errors)


def _write_meta(path,meta):
    Path(str(path)+'.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def export_csv(project,key,path,scope='domain',number=None,kind='rate'):
    r,terms,totals=selection(project,key,scope,number,kind)
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f); w.writerow(['Term','Inflow','Outflow','Difference','Discrepancy, %','Units'])
        for t in terms: w.writerow([t.name,*map(_clean_zero,(t.inflow,t.outflow,t.inflow-t.outflow)),'',_unit(project,kind)])
        w.writerow(['TOTAL',*map(_clean_zero,totals),_unit(project,kind)])
    _write_meta(path,metadata(project,r,terms,totals,scope,number,kind,'table'))
