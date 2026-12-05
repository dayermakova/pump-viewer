"""Matplotlib-only report generation. Explicit sources; no inferred baseline or zones."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import math
import os
import textwrap
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.collections import PolyCollection
from pump_viewer.analysis.work import checkpoint
from pump_viewer.io.gis.source import load_map, _plane
from pump_viewer.io.gis.contours import line_features, figure
from pump_viewer.io.gis.formats import read_overlay
from pump_viewer.io.modflow.scenario_compare import saved_index


def text_page(title, lines):
    fig=Figure(figsize=(8.27,11.69)); fig.text(.08,.94,title,fontsize=19,weight='bold',va='top')
    y=.87
    for line in lines:
        for row in textwrap.wrap(str(line),width=92) or ['']:
            fig.text(.08,y,row,fontsize=10,va='top'); y-=.023
        y-=.012
    return fig


def table_pages(title, rows, columns, note=''):
    # Chunk tables to preserve readable text and never clip rows.
    for i in range(0,len(rows) or 1,20):
        fig=Figure(figsize=(11.69,8.27)); ax=fig.add_axes([.06,.12,.88,.72]); ax.axis('off')
        fig.text(.06,.94,title,fontsize=17,weight='bold'); fig.text(.06,.89,f'Rows {i+1}–{min(i+20,len(rows))} of {len(rows)}' if rows else 'No rows',fontsize=10)
        data=[[('—' if r.get(k) is None else f'{r[k]:.7g}' if isinstance(r[k],(float,np.floating)) else str(r[k])) for k in columns] for r in rows[i:i+20]]
        if data:
            t=ax.table(cellText=data,colLabels=columns,loc='upper center',cellLoc='left'); t.auto_set_font_size(False); t.set_fontsize(9); t.scale(1,1.35)
            for (j,k),cell in t.get_celld().items():
                cell.set_edgecolor('#d4dce4'); cell.set_facecolor('#e4edf5' if j==0 else ('#f5f8fa' if j%2==0 else 'white'))
        fig.text(.06,.055,'\n'.join(textwrap.wrap(note,140)),fontsize=8,va='bottom')
        yield fig


def structured_section(ds,index,row):
    g=ds.grid
    if not 1<=row<=g.nrow: raise ValueError('Section row outside grid')
    j=row-1; x=np.r_[0,np.cumsum(g.delr)]; polys=[]; values=[]
    for k in range(g.nlay):
        a=_plane(ds,index,k)[j]
        for i in range(g.ncol):
            z,t=g.botm[k,j,i],g.layer_top(k)[j,i]
            polys.append([(x[i],z),(x[i+1],z),(x[i+1],t),(x[i],t)]); values.append(float(a[i]) if not np.ma.is_masked(a[i]) else np.nan)
    fig=Figure(figsize=(10,6),layout='constrained'); ax=fig.add_subplot(); c=PolyCollection(polys,array=np.ma.masked_invalid(values),cmap='viridis',edgecolors='#65717c',linewidths=.3); ax.add_collection(c); ax.autoscale_view(); ax.set(title=f'Head section — row {row}',xlabel='Distance along columns (m)',ylabel='Elevation (m)'); fig.colorbar(c,ax=ax,label='Head (m)'); return fig


def series_figure(times,means,unit,layer,minimum=None,maximum=None):
    fig=Figure(figsize=(10,6),layout='constrained'); ax=fig.add_subplot(); ax.plot(times,means,'o-',markersize=3,label='Mean');
    if minimum is not None: ax.fill_between(times,minimum,maximum,alpha=.18,label='Min–max'); ax.legend()
    ax.set(title=f'Unweighted mean valid cell head — layer {layer}',xlabel=f'TOTIM ({unit})',ylabel='Head (m)'); ax.grid(alpha=.25); return fig


def image_page(path,title):
    from matplotlib.image import imread
    fig=Figure(figsize=(11.69,8.27),layout='constrained'); ax=fig.add_subplot(); ax.imshow(imread(path)); ax.set_title(title); ax.axis('off'); return fig


def generate(a):
    project=a.modflow or a.pmwin
    if a.pmwin and a.disv: raise ValueError('DISV requires MF6')
    if a.disv and a.section_row is not None: raise ValueError('DISV uses --section-line')
    if not a.disv and a.section_line is not None: raise ValueError('Structured report uses --section-row')
    if a.pmwin and a.obs_output: raise ValueError('MF6 OBS cannot be used with PMWIN')
    if a.obs_output and not a.observations: raise ValueError('--obs-output requires --observations')
    if a.baseline_time is not None and (not a.disv or not a.baseline): raise ValueError('--baseline-time requires DISV baseline')
    if a.site and not a.observations: raise ValueError('--site requires --observations')
    out=Path(a.output).expanduser().resolve()
    if out.suffix.lower()!='.pdf': raise ValueError('Output must end in .pdf')
    if out.exists(): raise ValueError('Output PDF exists; choose a new path')
    side=out.with_suffix('.json')
    if side.exists(): raise ValueError('Output JSON exists; choose a new path')
    out.parent.mkdir(parents=True,exist_ok=True)
    with ExitStack() as stack, TemporaryDirectory(prefix='.pv-report-',dir=out.parent) as tmp:
        tmp=Path(tmp); pdfpath=tmp/'report.pdf'; manifest=tmp/'report.json'
        if a.disv:
            from pump_viewer.io.modflow import disv as d
            ds=stack.enter_context(d.Project(project)); axis=ds.head.time_axis; active=ds.grid.active
        else:
            from pump_viewer.io.modflow import load_modflow_project
            from pump_viewer.io.pmwin import PmwinAdapter
            ds=PmwinAdapter(project).load() if a.pmwin else load_modflow_project(project); stack.callback(ds.close); axis=ds.heads.time_axis; active=ds.boundaries.ibound!=0
        if a.obs_output and not a.disv and ds.metadata.source_format!='mf6': raise ValueError('OBS output requires MF6')
        if not 1<=a.layer<=ds.grid.shape[0]: raise ValueError('Layer outside grid')
        time=axis.by_index(len(axis)-1).totim if a.totim is None else a.totim; index=saved_index(axis,time); time=axis.by_index(index).totim
        meta=dict(project=Path(project).name if a.pmwin else Path(project).parent.name+'/'+Path(project).name,grid='DISV' if a.disv else 'PMWIN' if a.pmwin else 'DIS',layer=a.layer,totim=time,time_unit=axis.unit.value,sections=[],omitted={},pages=0)
        reference = 'Not supplied'
        if a.baseline:
            if a.disv:
                reference = Path(a.baseline).name
            else:
                from pump_viewer.ui.model import load_baseline, reference_label
                ref = load_baseline(ds, a.baseline)
                stack.callback(ref.close)
                reference = reference_label(ref)
            meta['reference'] = reference
        def save(pdf,fig,label):
            checkpoint('Writing '+label+'…'); meta['pages']+=1
            engine=fig.get_layout_engine()
            if engine is not None and type(engine).__name__=='ConstrainedLayoutEngine': engine.set(rect=(.015,.035,.97,.95))
            fig.text(.98,.015,f'Pump Viewer | {meta["pages"]}',ha='right',fontsize=8,color='#526477'); pdf.savefig(fig); fig.clear(); meta['sections'].append(label)
        def map_page(pdf,kind):
            data=load_map(project,pmwin=bool(a.pmwin),disv=a.disv,kind=kind,layer=a.layer,time=time,baseline=a.baseline if kind=='drawdown' else None,baseline_time=a.baseline_time if kind=='drawdown' else None,georef=a.georef,crs=a.crs)
            lines,levels=line_features(data,step=a.step); overlays=[]
            for path in a.overlay: overlays.extend(read_overlay(path,data.metadata['crs'],native=a.overlay_native))
            meta[kind]=dict(data.metadata,valid_cells=int(data.values.count()),minimum=float(data.values.min()),maximum=float(data.values.max()),levels=levels,contour_features=len(lines),overlay_features=len(overlays))
            save(pdf,figure(data,lines,overlays),kind)
        with PdfPages(pdfpath,metadata={'Title':'Pump Viewer — model results report','Author':'Pump Viewer','Subject':'Saved model results; not independent engineering validation'}) as pdf:
            save(pdf,text_page('Groundwater model report',[f'Project: {meta["project"]}',f'Grid: {meta["grid"]}; dimensions: {ds.grid.shape}',f'Layer: {a.layer}; saved TOTIM: {time:g} {axis.unit.value}',f'Baseline: {reference}' ,f'Zones: {Path(a.zones).name if a.zones else "Not supplied"}',f'Measurements: {Path(a.observations).name if a.observations else "Not supplied"}','Read-only postprocessing. Saved outputs are not proof of model calibration or physical validity. Flow rates are instantaneous; no cumulative volumes are inferred. Head means are unweighted across valid cells.']), 'overview')
            map_page(pdf,'head')
            if a.baseline: map_page(pdf,'drawdown')
            else: meta['omitted']['drawdown']='No explicit baseline supplied'
            if a.disv:
                line=a.section_line
                if line is None:
                    # Span the grid along the model X axis through an active cell.
                    valid=np.flatnonzero(active[a.layer-1]); c=ds.grid.centers[valid[len(valid)//2]]
                    angle=math.radians(ds.grid.origin[2]); direction=np.array([math.cos(angle),math.sin(angle)]); normal=np.array([-direction[1],direction[0]])
                    vertices=np.concatenate(ds.grid.polygons); extent=(vertices-c)@direction; span=max(float(np.ptp(extent)),1.)
                    for offset in (0.,span*1e-8,-span*1e-8,span*1e-5):
                        start=c+normal*offset+direction*(extent.min()-span*.01); end=c+normal*offset+direction*(extent.max()+span*.01)
                        try: ds.grid.intervals(start,end)
                        except ValueError: continue
                        line=[*start,*end]; break
                    if line is None: raise ValueError('Specify --section-line for this DISV grid')
                fig=d.figure_section(ds.grid,ds.read('head',time),line,'Head section','m'); meta['section_line']=list(map(float,line))
            else:
                row=a.section_row if a.section_row is not None else (ds.grid.nrow+1)//2; fig=structured_section(ds,index,row); meta['section_row']=row
            save(pdf,fig,'section')
            times=[]; means=[]; minimum=[]; maximum=[]
            for k,point in enumerate(axis.points):
                checkpoint('Reading saved head series…'); v=ds.read_layer('head',point.totim,a.layer-1) if a.disv else _plane(ds,k,a.layer-1)
                times.append(point.totim); means.append(float(v.mean()) if v.count() else None); minimum.append(float(v.min()) if v.count() else None); maximum.append(float(v.max()) if v.count() else None)
            meta['head_series']=dict(totim=times,mean=means,min=minimum,max=maximum,definition='unweighted mean of valid cells in selected layer')
            save(pdf,series_figure(times,[np.nan if x is None else x for x in means],axis.unit.value,a.layer,[np.nan if x is None else x for x in minimum],[np.nan if x is None else x for x in maximum]),'head_timeseries')
            from pump_viewer.io.budget import zonebudget as zb
            if a.disv:
                if ds.cbc and ds.cbc.is_file():
                    result=d.zonebudget(ds,active.astype(np.int32),time); rows=result['components']; total=result['totals']; note=f"Rate units: m³ / {result['time_unit']}. "+result['warning']; meta['budget']=result
                else: rows=total=None; meta['omitted']['budget']='No saved CBC'
            else:
                from pump_viewer.io.budget.service import BudgetProject
                from pump_viewer.io.budget.export import selection,metadata
                bp=BudgetProject.from_dataset(ds)
                if bp.cbc: stack.callback(bp.cbc.close)
                keys=[key for key in bp.keys if bp.totim(key) is not None and math.isclose(bp.totim(key),time,rel_tol=1e-7,abs_tol=1e-7)]
                if len(keys)==1:
                    r,terms,totals=selection(bp,keys[0]); b=metadata(bp,r,terms,totals,'domain',None,'rate','table'); meta['budget']=b; rows=b['terms']; total=[b['totals']]; note=f"{b['source_kind']}; {b['units']}. "+str(b['source_note'] or '')+' '+'; '.join(b['warnings'])
                else: rows=total=None; meta['omitted']['budget']='No unique saved budget at selected TOTIM' + (': '+'; '.join(bp.errors) if bp.errors else '')
            if rows is not None:
                for fig in table_pages('Domain water budget — saved rates',rows,list(rows[0]) if rows else ['component'],note): save(pdf,fig,'budget_components')
                for fig in table_pages('Domain water budget — totals',total,list(total[0]),note): save(pdf,fig,'budget_totals')
            if a.zones:
                result=d.zonebudget(ds,a.zones,time) if a.disv else zb.calculate(project,a.zones,pmwin=bool(a.pmwin),totim=time); meta['zonebudget']=result
                for name in ('totals','components','transfers'):
                    rows=result[name]; cols=list(rows[0]) if rows else ['from_zone','to_zone','rate'];
                    for fig in table_pages('Zone Budget — '+name,rows,cols,f"Rate units: {result['length_unit']} cubed / {result['time_unit']}. "+result['warning']): save(pdf,fig,'zone_'+name)
            else: meta['omitted']['zonebudget']='No zone map supplied'
            if a.observations:
                from pump_viewer.io.observations import calibration as cal
                folder=tmp/'calibration'
                if a.disv:
                    pairs,info=d.calibration(ds,a.observations,a.obs_output)
                else:
                    # Structured legacy and PMWIN use the same validated dataset.
                    r=cal.evaluate(ds,cal.read_csv(a.observations),cal.read_obs(a.obs_output) if a.obs_output else None); pairs,info=r.rows,r.metadata
                valid=[r for r in pairs if r['status']=='ok']; meta['calibration']=dict(info)
                save(pdf,text_page('Calibration statistics',[f'{k}: {v}' for k,v in info['statistics'].items()]+[f"Excluded pairs: {info['excluded']}", 'Residual = calculated − observed. NRMSE = 100 × RMSE / observed range.']), 'calibration_statistics')
                if valid:
                    chosen=[r for r in valid if r['layer']==a.layer and math.isclose(r['totim'],time,rel_tol=1e-9,abs_tol=1e-9)]
                    if not chosen:
                        # Measurements may be saved at other times; label actual map selection.
                        chosen=[max(valid,key=lambda row:row['totim'])]
                    mt,ml=chosen[0]['totim'],chosen[0]['layer']; site=a.site or sorted({r['id'] for r in valid})[0]
                    if a.disv: d.export_calibration(ds,pairs,info,folder,mt,ml,site)
                    else: cal.export(r,folder,time=mt,layer=ml,site=site)
                    meta['calibration']=json.loads((folder/'calibration.json').read_text())
                    for name in ('scatter','map','timeseries'):
                        suffix=f' | layer {ml}, TOTIM {mt:g}' if name=='map' else ''
                        save(pdf,image_page(folder/(name+'.png'),'Calibration — '+name+suffix),'calibration_'+name)
                else: meta['omitted']['calibration_plots']='No valid paired measurements'
            else: meta['omitted']['calibration']='No independent measurements supplied'
            from pump_viewer.io.diagnostics.engine import evaluate,figure as diagnostic_figure
            diagnostic=evaluate(project,pmwin=bool(a.pmwin),disv=a.disv,time=time,layer=a.layer,dataset=ds,georef=a.georef)
            dm=diagnostic[0]; meta['diagnostics']=dm
            counts=dm['counts']; thresholds=dm['thresholds']; measured=[abs(r['percent_discrepancy']) for r in dm['budget_steps'] if r['percent_discrepancy'] is not None]
            lines=[f"Saved state: {time:g} {axis.unit.value}; all layers; active {dm['active']}, valid {dm['valid']}, inactive {dm['inactive']}",
                   f"Dry {counts['dry']}; newly dry {counts['newly_dry']}; active no-flow marker {counts['noflow']}; missing {counts['missing']}; nonfinite {counts['nonfinite']}",
                   f"Above top {counts['above_top']} (informational); below bottom {counts['below_bottom']}; high horizontal gradient {counts['high_gradient']}",
                   f"Screening thresholds: gradient {thresholds['horizontal_gradient']:g}; budget {thresholds['budget_percent']:g}%; last outer change {thresholds['outer_dvmax']:g}",
                   f"Budget steps: {len(dm['budget_steps'])}; flagged: {sum(r['flagged'] for r in dm['budget_steps'])}; maximum absolute discrepancy: {f'{max(measured):.6g}%' if measured else 'unknown'}",
                   f"Listing files read: {len(dm['solver']['listings'])}; solver step records: {len(dm['solver']['steps'])}; findings: {len(dm['solver']['findings'])}",
                   f"Markers: HDRY={dm['markers']['hdry']}; HNOFLO={dm['markers']['hnoflo']}",
                   *dm['notes'][:5], 'Complete cell coordinates, flags, step budgets, solver messages and source warnings are included in the JSON companion.']
            save(pdf,text_page('Model diagnostics — screening summary',lines),'diagnostics_summary')
            fig=diagnostic_figure(diagnostic)
            ax=fig.axes[0]; ax.set_title(ax.get_title()+f"\nAll layers: {len(dm['issues'])} flagged cells | budget: {sum(r['flagged'] for r in dm['budget_steps'])}/{len(dm['budget_steps'])} warnings | solver: {len(dm['solver']['findings'])} findings",fontsize=10)
            fig.text(.05,.035,'Above-top heads can be normal in confined aquifers. Full diagnostic counts, cells and step history: JSON.',fontsize=8)
            save(pdf,fig,'diagnostics')
            save(pdf,text_page('Coverage and limitations',[f'{k}: {v}' for k,v in meta['omitted'].items()]+['Only saved times are used; no interpolation in time.','Contours are interpolated within valid cells; no external extrapolation.','Calibration statistics refer to all valid measurement pairs, not only the displayed time.']), 'coverage')
        manifest.write_text(json.dumps(meta,indent=2,allow_nan=False)+'\n',encoding='utf-8'); checkpoint('Finishing report…')
        # Publish only after all computations and PDF writing succeed.
        os.replace(pdfpath,out)
        try: os.replace(manifest,side)
        except OSError: out.unlink(); raise
    return meta
