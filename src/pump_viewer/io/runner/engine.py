"""Run trusted local MODFLOW executables; never run inside the source directory."""
from __future__ import annotations

import csv
import json
import math
import os
from pathlib import Path, PureWindowsPath
import queue
import re
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass


class RunError(ValueError):
    pass


class Cancelled(RunError):
    pass


@dataclass(frozen=True)
class Plan:
    source: Path
    name: str
    engine: str
    executable: Path
    pmwin: bool = False


def plan(project, executable=None, *, pmwin=False, namefile=None):
    if not str(project or '').strip(): raise RunError('Select a project name file or directory')
    p = Path(project).expanduser().resolve(strict=True)
    if p.is_dir():
        if namefile:
            if Path(namefile).name != namefile:
                raise RunError('Name file must be a basename in the project directory')
            p = p / namefile
        elif not pmwin and (p / 'mfsim.nam').is_file():
            p = p / 'mfsim.nam'
        else:
            names = sorted(x for x in p.iterdir() if x.suffix.lower() == '.nam' and x.name.lower() != 'mfsim.nam')
            if len(names) != 1:
                raise RunError('Select a runnable MODFLOW-2005 NAM explicitly; PMWIN results alone cannot be run')
            p = names[0]
    elif namefile:
        raise RunError('--namefile requires a project directory')
    if not p.is_file() or p.suffix.lower() != '.nam':
        raise RunError('Select a MODFLOW name file (.nam)')
    engine = 'mf6' if p.name.lower() == 'mfsim.nam' else 'mf2005'
    if pmwin and engine != 'mf2005':
        raise RunError('PMWIN run requires a MODFLOW-2005 name file')
    if engine == 'mf6' and p.name != 'mfsim.nam':
        raise RunError('MF6 requires the exact filename mfsim.nam')
    candidate = executable or os.environ.get('PV_MF6_EXE' if engine == 'mf6' else 'PV_MF2005_EXE') or engine
    exe = shutil.which(os.path.expanduser(str(candidate)))
    if not exe:
        raise RunError(f'{engine} executable not found: {candidate}; select --exe or install the solver')
    return Plan(p.parent, p.name, engine, Path(exe).resolve(), pmwin)


def _check(cancel):
    if cancel.is_set():
        raise Cancelled('Cancelled')


def _tokens(line):
    # POSIX tokenization without interpreting Windows separators or escapes.
    lex = shlex.shlex(line, posix=True)
    lex.whitespace_split = True
    lex.commenters = '#!'
    lex.escape = ''
    return list(lex)


def _safe(raw):
    p = Path(raw)
    w = PureWindowsPath(raw)
    if not raw or p.is_absolute() or w.drive or w.root or '\\' in raw or '..' in p.parts or raw.startswith(('~', '$')):
        raise RunError(f'External or non-portable path is not supported: {raw!r}')
    return p


def _input_records(path):
    try:
        with path.open(encoding='utf-8-sig', errors='strict') as f:
            for i, line in enumerate(f, 1):
                try:
                    tokens = _tokens(line)
                except ValueError as exc:
                    raise RunError(f'{path.name}:{i}: invalid input quoting') from exc
                if tokens:
                    yield tokens
    except UnicodeError as exc:
        raise RunError(f'Unsupported text encoding: {path.name}') from exc


def inspect(root, name, engine):
    """Inspect declared input references; conservative support for self-contained models.

    Return output paths, head paths, IMS paths, listing paths and grid type.
    This is not a security sandbox for arbitrary solver executables.
    """
    root = Path(root)
    inputs, outputs, heads, ims, lists = set(), set(), set(), set(), set()
    disv = False
    default_lists = set()
    models=[]
    pending = []
    def ref(raw, parent, *, output=False):
        rel = _safe(raw)
        candidates = [root / rel, parent / rel]
        if output:
            # MF6 paths are relative to the simulation working directory.
            # Reject ambiguous nested output/input paths instead of guessing.
            target = candidates[0]
        else:
            existing = list(dict.fromkeys(x for x in candidates if x.is_file()))
            if len(existing) != 1:
                raise RunError(f'Missing or ambiguous input reference: {raw}')
            target = existing[0]
        if not target.resolve().is_relative_to(root.resolve()):
            # File symlinks are materialized before inspection, so no escape is permitted here.
            raise RunError(f'Path outside working copy: {raw}')
        return target
    def enqueue(raw, parent, kind='text'):
        target = ref(raw, parent)
        if target not in inputs:
            inputs.add(target); pending.append((target, kind))
        return target
    nam = enqueue(name, root, 'sim' if engine == 'mf6' else 'legacy')
    units = {}
    oc = None
    if engine == 'mf2005':
        for t in _input_records(nam):
            if len(t) < 3:
                raise RunError('Invalid MODFLOW-2005 name file record')
            kind = t[0].upper()
            try: unit = int(t[1])
            except ValueError as exc: raise RunError('Invalid MODFLOW-2005 unit') from exc
            _safe(t[2]); units[unit] = (kind, t[2], [s.upper() for s in t[3:]])
        types = {x[0] for x in units.values()}
        if not {'DIS', 'BAS6', 'OC'} <= types or 'NWT' in types:
            raise RunError('Only runnable MODFLOW-2005 DIS/BAS6/OC models are supported; export PMWIN inputs first')
        for kind, raw, opts in units.values():
            if kind == 'LIST':
                p = ref(raw, root, output=True); outputs.add(p); lists.add(p)
            elif kind in ('DATA','DATA(BINARY)'):
                if 'REPLACE' in opts: outputs.add(ref(raw, root, output=True))
                if 'OLD' in opts: inputs.add(ref(raw, root))
                # Other DATA entries may be input arrays or output; never delete speculatively.
            else:
                p = enqueue(raw, root)
                if kind == 'OC': oc = p
        rows = list(_input_records(oc)); unit = None
        for t in rows:
            u = [s.upper() for s in t]
            if u[:3] == ['HEAD','SAVE','UNIT'] and len(t) >= 4: unit = int(t[3]); break
        if unit is None and rows and len(rows[0]) >= 4:
            try: unit = int(rows[0][2])
            except ValueError: pass
        if unit not in units or units[unit][0] != 'DATA(BINARY)' or 'OLD' in units[unit][2]:
            raise RunError('OC must declare a binary HEAD output unit in NAM')
        h = ref(units[unit][1], root, output=True); heads.add(h); outputs.add(h)
    while pending:
        path, kind = pending.pop()
        if kind == 'legacy': continue
        for t in _input_records(path):
            u = [s.upper() for s in t]
            # Validate obvious path escapes in all reachable input text, even outside known directives.
            for token in t:
                if token.startswith(('/', '\\', '~', '$')) or PureWindowsPath(token).drive or '..' in Path(token).parts or '..' in PureWindowsPath(token).parts:
                    _safe(token)
            if engine == 'mf6':
                if kind == 'sim' and u[0] == 'CONTINUE':
                    raise RunError('MF6 CONTINUE is not supported: non-converged runs must not open automatically')
                if u[0] in ('GWF6','GWT6','GWE6','PRT6'):
                    if len(t) < 3: raise RunError('Invalid MF6 model reference')
                    if _safe(t[1]).parent != Path('.'): raise RunError('Nested MF6 model name files are not supported in MVP-14; use a flat exported project')
                    if kind=='sim': models.append(u[0])
                    enqueue(t[1], path.parent, 'model')
                    default_lists.add(ref(t[2]+'.lst', root, output=True))
                elif u[0] == 'IMS6':
                    if len(t)<2 or _safe(t[1]).parent!=Path('.'): raise RunError('Nested IMS package paths are not supported in MVP-14')
                    ims.add(enqueue(t[1], path.parent, 'ims'))
                elif u[0] == 'TDIS6' or (kind in ('sim','model') and re.fullmatch(r'[A-Z0-9-]+6', u[0])):
                    if len(t) < 2: raise RunError('Invalid MF6 package reference')
                    package=enqueue(t[1], path.parent)
                    if u[0]=='DISU6': raise RunError('DISU results are not supported by the viewer')
                    if u[0] in ('DIS6','DISV6'):
                        outputs.add(Path(str(package)+'.grb'))
                    if u[0] == 'DISV6': disv = True
                elif u[0] == 'LIST' and len(t) > 1:
                    p = ref(t[1], path.parent, output=True); outputs.add(p); lists.add(p)
            for i, word in enumerate(u[:-1]):
                if word == 'FILEOUT':
                    p = ref(t[i+1], path.parent, output=True); outputs.add(p)
                    if i and u[i-1] == 'HEAD': heads.add(p)
                elif word in ('FILEIN','OPEN/CLOSE'):
                    if i and u[i-1]=='ATS6': raise RunError('Adaptive time stepping is not supported by the viewer')
                    if word == 'OPEN/CLOSE' and any('BINARY' in x for x in u[i+2:]):
                        inputs.add(ref(t[i+1], path.parent))
                    else: enqueue(t[i+1], path.parent)
                elif word == 'EXTERNAL' and engine == 'mf2005':
                    try: rec = units[int(t[i+1])]
                    except (KeyError, ValueError) as exc: raise RunError('Unknown EXTERNAL unit') from exc
                    p = ref(rec[1], root); inputs.add(p)
    if engine == 'mf6':
        lists.add(root / 'mfsim.lst'); lists.update(default_lists); outputs.update(lists)
        if not ims: raise RunError('No IMS solver declared in mfsim.nam')
        if models.count('GWF6')!=1 or models.count('GWT6')>1 or set(models)-{'GWF6','GWT6'}:
            raise RunError('Runner supports one GWF model with optional single GWT')
    if engine == 'mf2005':
        # Ambiguous existing binary DATA may be an input via a numeric unit.
        # Do not silently delete it. Require OLD/REPLACE or an explicit known role.
        for kind, raw, opts in units.values():
            if kind!='DATA(BINARY)': continue
            candidate=ref(raw,root,output=True)
            if candidate in inputs or candidate in outputs: continue
            if candidate.exists():
                raise RunError(f'Ambiguous existing binary DATA {raw!r}; declare OLD (input) or REPLACE (output) in the source NAM or run from a clean export')
            outputs.add(candidate)
    if not heads: raise RunError('No binary HEAD FILEOUT configured in model output control')
    if inputs & outputs: raise RunError('A declared output is also used as input; cannot safely rerun')
    return outputs, heads, ims, lists, disv


def _copy(source, dest, cancel, progress):
    for current, dirs, files in os.walk(source, followlinks=False):
        _check(cancel)
        current = Path(current); target = dest / current.relative_to(source)
        target.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            if (current/d).is_symlink(): raise RunError('Directory symlinks are not supported in runnable projects')
        for filename in files:
            _check(cancel); path = current / filename
            if not stat.S_ISREG(path.stat().st_mode): raise RunError(f'Not a regular file: {path}')
            # File symlinks and hardlinks become independent regular copies.
            with path.open('rb') as src, (target / filename).open('xb') as dst:
                while chunk := src.read(4 * 1024 * 1024):
                    _check(cancel); dst.write(chunk)
        progress('Copied ' + str(current.relative_to(source)))


def _enable_ims(root, ims, outputs):
    """Enable outer iteration diagnostic CSV in the COPY only; retain existing options."""
    paths = []
    for i, p in enumerate(sorted(ims), 1):
        rows = list(_input_records(p))
        found = [t for t in rows if t[0].upper() == 'CSV_OUTER_OUTPUT']
        if found:
            t = found[0]
            if len(t) != 3 or t[1].upper() != 'FILEOUT': raise RunError('Invalid IMS CSV_OUTER_OUTPUT')
            paths.append(root / _safe(t[2])); continue
        output = root / f'pv-outer-{i}.csv'
        if output.exists() or output in outputs: raise RunError(f'Diagnostic filename collision: {output.name}')
        text = p.read_text(encoding='utf-8-sig')
        directive = f'  CSV_OUTER_OUTPUT FILEOUT {output.name}\n'
        match = re.search(r'(?im)^\s*BEGIN[ \t]+OPTIONS[^\n]*\n', text)
        if match: text = text[:match.end()] + directive + text[match.end():]
        else: text = 'BEGIN OPTIONS\n' + directive + 'END OPTIONS\n\n' + text
        p.write_text(text, encoding='utf-8'); paths.append(output); outputs.add(output)
    return paths


def convergence(csv_paths, listing_paths):
    """Actual diagnostics, not invented residuals. MF6 outer dvmax / classic iteration counts."""
    series = []
    for path in csv_paths:
        if not path.is_file(): continue
        points = []
        try:
            with path.open(encoding='utf-8-sig', errors='replace', newline='') as f:
                for row in csv.DictReader(f):
                    r = {str(k).strip().lower(): v for k,v in row.items()}
                    try:
                        val = float(r['solution_outer_dvmax'].replace('D','E').replace('d','e'))
                        totim = float(r['totim'].replace('D','E').replace('d','e'))
                        kper,kstp,nouter = (int(r[k]) for k in ('kper','kstp','nouter'))
                        if not math.isfinite(val) or not math.isfinite(totim): continue
                        points.append(dict(kper=kper,kstp=kstp,outer=nouter,totim=totim,value=abs(val)))
                    except (KeyError, ValueError, AttributeError, TypeError): continue
        except OSError: continue
        if points: series.append(dict(name=path.name,metric='outer_dvmax',points=points))
    pattern = re.compile(r'(\d+)\s+(?:(?:TOTAL|INTERNAL|EXTERNAL)\s+)?ITERATION(?:S|\(S\))?\s+FOR\s+TIME\s+STEP\s+(\d+)\s+IN\s+STRESS\s+PERIOD\s+(\d+)',re.I)
    for path in listing_paths:
        if not path.is_file(): continue
        points=[]
        try:
            with path.open(errors='replace') as f:
                for line in f:
                    m=pattern.search(line)
                    if m: points.append(dict(kper=int(m[3]),kstp=int(m[2]),value=int(m[1])))
        except OSError: continue
        if points: series.append(dict(name=path.name,metric='reported_iterations',points=points))
    return series


def _stop(proc):
    """Stop the private solver group, falling back to the owned child on EPERM.

    Darwin may deny a group signal (including signal 0) even when the child
    itself is signalable. Never silently claim the group was stopped in that
    case. Waits are bounded even when the operating system denies cancellation.
    """
    warnings = []

    def group_signal(sig):
        try:
            os.killpg(proc.pid, sig)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return None

    def child_signal(sig):
        if proc.poll() is None:
            try:
                proc.send_signal(sig)
            except ProcessLookupError:
                pass
            except PermissionError as exc:
                if proc.poll() is None:
                    raise RunError('OS denied a signal to the solver process') from exc

    if os.name == 'posix':
        term = group_signal(signal.SIGTERM)
        if term is not True:
            if term is None:
                warnings.append('SIGTERM to solver process group denied; used direct solver signal')
            child_signal(signal.SIGTERM)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            proc.poll()
            if group_signal(0) is False:
                break
            time.sleep(.05)
        else:
            killed = group_signal(signal.SIGKILL)
            if killed is None:
                warnings.append('SIGKILL to solver process group denied; descendant termination could not be verified')
        # Also cover a solver that is no longer reachable through its original
        # group. The Popen object identifies the child started by this runner.
        child_signal(signal.SIGKILL)
    else:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired as exc:
        raise RunError('Solver did not exit after cancellation; inspect the process before retrying') from exc
    return warnings


def run(p: Plan, *, work_root=None, cancel=None, on_log=lambda s:None, on_progress=lambda s:None, on_diagnostics=lambda s:None):
    cancel = cancel or threading.Event()
    parent = Path(work_root or tempfile.gettempdir()).expanduser().resolve()
    if parent.is_relative_to(p.source): raise RunError('Run directory must be outside source project')
    parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='pv-run-',dir=parent)); copy = work/'model'
    result = dict(status='failed', engine=p.engine, source=str(p.source/p.name), model=str(copy/p.name), workdir=str(work), returncode=None, normal_termination=False, diagnostics=[], viewer_args=None, error=None)
    start=time.monotonic(); proc=None; reader=None; abort_reader=threading.Event(); stop_attempted=False
    def stop_solver():
        nonlocal stop_attempted
        stop_attempted=True
        warnings=_stop(proc)
        if warnings:
            result['cleanup_warning']='; '.join(warnings)
    try:
        _copy(p.source,copy,cancel,on_progress)
        _check(cancel); on_progress('Validating working copy')
        outputs, heads, ims, lists, disv=inspect(copy,p.name,p.engine)
        diag=_enable_ims(copy,ims,outputs) if p.engine=='mf6' else []
        # Never mistake previous outputs for successful new results.
        for path in outputs:
            _check(cancel)
            if path.exists():
                if not path.is_file(): raise RunError(f'Output path is not a regular file: {path.name}')
                path.unlink()
            path.parent.mkdir(parents=True,exist_ok=True)
        args=[str(p.executable)] + ([p.name] if p.engine=='mf2005' else [])
        result['argv']=args
        _check(cancel); on_progress('Starting solver')
        env=os.environ.copy()
        # Flush Fortran stdout more promptly where supported.
        env['GFORTRAN_UNBUFFERED_ALL']='1'
        # Restore the host library search path for a solver launched from a frozen app.
        for var in ('LD_LIBRARY_PATH','DYLD_LIBRARY_PATH'):
            if var+'_ORIG' in env: env[var]=env[var+'_ORIG']
            elif getattr(__import__('sys'),'frozen',False): env.pop(var,None)
        proc=subprocess.Popen(args,cwd=copy,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,start_new_session=(os.name=='posix'))
        q=queue.Queue(maxsize=256); eof=threading.Event()
        def read():
            try:
                for raw in iter(proc.stdout.readline,b''):
                    while not abort_reader.is_set():
                        try: q.put(raw,timeout=.1); break
                        except queue.Full: pass
            finally: eof.set()
        reader=threading.Thread(target=read,daemon=True); reader.start()
        normal=False; nonconv=False; last=0.; stopped=False
        bad=re.compile(r'failed to (?:meet (?:solver )?convergence|converge)|convergence failure(?:s)?\s+occurred',re.I)
        with (work/'solver.log').open('wb') as log:
            while not (eof.is_set() and q.empty() and proc.poll() is not None):
                if cancel.is_set() and not stopped:
                    stop_solver(); stopped=True; abort_reader.set()
                    # Even a child holding stdout open must not block cancellation.
                    break
                try: raw=q.get(timeout=.1)
                except queue.Empty: raw=None
                if raw is not None:
                    log.write(raw); log.flush()
                    s=raw.decode('utf-8','replace').rstrip('\r\n'); on_log(s)
                    normal |= 'normal termination' in s.lower() and 'abnormal termination' not in s.lower()
                    nonconv |= bool(bad.search(s))
                if time.monotonic()-last>=1.:
                    on_diagnostics(convergence(diag,lists if p.engine=='mf2005' else [])); last=time.monotonic()
        result['returncode']=proc.wait(); result['normal_termination']=normal
        result['diagnostics']=convergence(diag,lists if p.engine=='mf2005' else [])
        on_diagnostics(result['diagnostics']); _check(cancel)
        for listing in lists:
            if listing.is_file():
                with listing.open(errors='replace') as f:
                    nonconv |= any(bad.search(line) is not None for line in f)
        if result['returncode']!=0 or not normal or nonconv:
            raise RunError('Solver did not terminate normally or reported non-convergence; inspect solver.log and listings')
        if not all(x.is_file() and x.stat().st_size>0 for x in heads):
            raise RunError('Solver produced no fresh configured HEAD output')
        result['head_outputs']=[str(x) for x in sorted(heads)]
        # Avoid displaying copied, stale classic budget/listing output.
        stale=[x for x in copy.iterdir() if x.is_file() and (x.name.lower() in ('budget.dat','output.dat') or x.suffix.lower() in ('.cbc','.bud','.cbb','.lst','.list')) and x not in outputs]
        if p.engine=='mf2005' and stale:
            result['status']='success'; result['open_warning']='Stale/unclassified classic output in working copy; automatic viewer opening disabled: '+', '.join(x.name for x in stale)
        elif p.pmwin and (copy/'heads.dat') in heads and (copy/'discret.dat').is_file() and (copy/'bas.dat').is_file():
            viewer=['--pmwin',str(copy)]
        elif disv: viewer=['disv','--modflow',str(copy/p.name),'--gui']
        else: viewer=['--modflow',str(copy/p.name)]
        if not (p.engine=='mf2005' and stale): result.update(status='success',viewer_args=viewer)
    except (Cancelled, KeyboardInterrupt):
        cancel.set(); result.update(status='cancelled',error='Cancelled')
    except Exception as exc:
        result['error']=str(exc)
    finally:
        if proc is not None:
            abort_reader.set()
            if not stop_attempted and (proc.poll() is None or (reader is not None and reader.is_alive())):
                try:
                    stop_solver()
                except Exception as exc:
                    result.update(status='failed', viewer_args=None, error=f'Solver cleanup failed: {exc}')
            if stop_attempted and proc.poll() is None:
                result.update(status='failed', viewer_args=None, error='Solver could not be stopped; inspect the process before retrying')
            # release blocked queue writer before joining the reader
            abort_reader.set()  # release any blocked queue writer after exceptions
            if reader is not None: reader.join(timeout=3)
            if proc.stdout is not None and (reader is None or not reader.is_alive()): proc.stdout.close()
            result['returncode']=proc.poll()
        result['elapsed_seconds']=time.monotonic()-start
        try:
            from .plot import save_plot
            save_plot(result['diagnostics'],work/'convergence.png')
        except Exception as exc:
            result['plot_warning']=str(exc)
        if cancel.is_set() and result['status']=='success':
            result.update(status='cancelled',viewer_args=None,error='Cancelled')
        (work/'run.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return result


def open_results(result):
    """Launch the same application, including when frozen by PyInstaller."""
    import sys
    if result.get('status')!='success' or not result.get('viewer_args'):
        raise RunError('No successful run to open')
    argv=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,'-m','pump_viewer']
    env=os.environ.copy()
    if getattr(sys,'frozen',False): env['PYINSTALLER_RESET_ENVIRONMENT']='1'
    return subprocess.Popen(argv+result['viewer_args'],cwd=result['workdir'],env=env,start_new_session=(os.name=='posix'))
