#!/usr/bin/env python3
"""Build and exercise a source-modified QtCore on a disposable copy only."""
import argparse, json, os, platform, shutil, subprocess, sys, tarfile, zipfile
from pathlib import Path
from lic02_rel10a import ROOT, Evidence, verify_app, sha

def run(args, log, cwd=None, env=None):
    with log.open('wb') as f:
        subprocess.run([str(x) for x in args], cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT, check=True)

def output(*args): return subprocess.check_output(args,text=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('app','evidence','sources','lab','project'): p.add_argument('--'+n,required=True,type=Path)
    p.add_argument('--jobs',type=int,default=2); a=p.parse_args()
    if platform.system()!='Darwin' or platform.machine()!='arm64': p.error('Native arm64 macOS required')
    app=a.app.resolve(); lab=a.lab.resolve(); project=a.project.resolve()
    if lab.exists() or any(lab==x or x in lab.parents for x in (app,ROOT,project)): p.error('Use a new independent lab directory')
    if not project.is_dir(): p.error('Project folder missing')
    if a.jobs<1: p.error('jobs must be positive')
    if shutil.disk_usage(lab.parent).free<25*1024**3: p.error('Need at least 25 GiB free')
    os.environ['PATH']=str(Path(sys.executable).parent)+os.pathsep+str(Path(sys.base_prefix)/'bin')+os.pathsep+os.environ['PATH']
    for tool in ('cmake','ninja','clang','xcrun','install_name_tool','otool','codesign','lipo','vtool'):
        if not shutil.which(tool): p.error('Missing tool: '+tool)
    source=a.sources/'qt-everywhere-src-6.12.0.tar.xz'
    expected={n:h for h,n in (line.split() for line in (ROOT/'licensing_templates/historical-source-sha256.txt').read_text().splitlines())}
    if sha(source)!=expected[source.name]: p.error('Qt source hash mismatch')
    e=Evidence(a.evidence); verify_app(e,app); lab.mkdir(); logs=lab/'logs'; logs.mkdir(); src=lab/'source'; src.mkdir(); build=lab/'build'; build.mkdir()
    with tarfile.open(source,'r:*') as t:
        members=[m for m in t if len(Path(m.name).parts)>1 and Path(m.name).parts[1]=='qtbase']
        if not members: raise RuntimeError('qtbase not found')
        t.extractall(src,members=members,filter='data')
    qt=next(src.glob('*/qtbase')); f=qt/'src/corelib/global/qlibraryinfo.cpp'; original=f.read_text(); marker='\n#include <cstdio>\n#include <cstdlib>\n__attribute__((constructor))\nstatic void pv_lic02_marker() { if (std::getenv("PV_LGPL_TEST_MARKER")) std::fputs("PV_LGPL_REPLACEMENT_TEST\\n", stderr); }\n'; f.write_text(original+marker)
    import difflib
    (logs/'qtcore-marker.diff').write_text(''.join(difflib.unified_diff(original.splitlines(True),(original+marker).splitlines(True),fromfile='qlibraryinfo.cpp',tofile='qlibraryinfo.cpp.modified')))
    cmd=[qt/'configure','-prefix',lab/'install','-opensource','-confirm-license','-release','-shared','-nomake','examples','-nomake','tests','--','-DCMAKE_OSX_ARCHITECTURES=arm64','-DCMAKE_OSX_DEPLOYMENT_TARGET=26.0']
    (logs/'commands.json').write_text(json.dumps({'configure':list(map(str,cmd)),'build':['cmake','--build','.','--target','Core','--parallel',str(a.jobs)],'source_sha256':sha(source)},indent=2))
    run(cmd,logs/'configure.log',build); run(['cmake','--build','.','--target','Core','--parallel',str(a.jobs)],logs/'build.log',build)
    binaries=[x for x in build.rglob('QtCore') if x.is_file() and not x.is_symlink() and x.parent.name=='A']
    if len(binaries)!=1: raise RuntimeError(f'Expected one built QtCore, found {binaries}')
    orig=app/'Contents/Frameworks/PySide6/Qt/lib/QtCore.framework/Versions/A/QtCore'; replacement=lab/'QtCore-normalized'; shutil.copy2(binaries[0],replacement); replacement.chmod(0o755)
    install_id=output('otool','-arch','arm64','-D',str(orig)).splitlines()[-1].strip()
    run(['install_name_tool','-id',install_id,replacement],logs/'normalize.log')
    def rpaths(x):
        import re
        return set(re.findall(r'cmd LC_RPATH\s+cmdsize \d+\s+path (.*?) \(offset',output('otool','-arch','arm64','-l',str(x))))
    old,new=rpaths(orig),rpaths(replacement)
    for r in sorted(new-old): subprocess.run(['install_name_tool','-delete_rpath',r,str(replacement)],check=True)
    for r in sorted(old-new): subprocess.run(['install_name_tool','-add_rpath',r,str(replacement)],check=True)
    def links(x): return {l.strip().split(' (compatibility version')[0] for l in output('otool','-arch','arm64','-L',str(x)).splitlines()[1:]}
    unexpected={l for l in links(replacement)-links(orig) if not l.startswith(('/usr/lib/','/System/Library/'))}
    if unexpected: raise RuntimeError(f'New non-system dependencies: {unexpected}')
    result=lab/'replacement'; run(['/bin/bash',ROOT/'build/lgpl_replacement_test.sh',app,replacement,result],logs/'replacement.log')
    copy=result/'PumpViewer-replacement.app'; exe=copy/'Contents/MacOS/PumpViewer'; env=dict(os.environ,PV_LGPL_TEST_MARKER='1',DYLD_PRINT_LIBRARIES='1',QT_QPA_PLATFORM='cocoa')
    print('Modified copy: open external-project, verify Head/Drawdown/3D, export PNG outside model, then close normally.',flush=True)
    with (logs/'gui.log').open('wb') as stream:
        rc=subprocess.run([str(exe),'--pmwin',str(project)],env=env,stdout=stream,stderr=subprocess.STDOUT).returncode
    text=(logs/'gui.log').read_text(errors='replace'); target=copy/'Contents/Frameworks/PySide6/Qt/lib/QtCore.framework/Versions/A/QtCore'
    loaded=any('dyld' in l.lower() and str(copy) in l and 'QtCore.framework' in l for l in text.splitlines())
    verify_app(e,app)
    checks={'gui_exit':rc,'constructor_marker':'PV_LGPL_REPLACEMENT_TEST' in text,'modified_copy_dyld_path':loaded,'original_unchanged':True,'original_qtcore_sha256':sha(orig),'replacement_qtcore_sha256':sha(target),'manual_gui_confirmation':False}
    if rc==0 and checks['constructor_marker'] and loaded:
        checks['manual_gui_confirmation']=input('Did Head, Drawdown, 3D and PNG export work on modified copy? Type YES only if observed: ').strip()=='YES'
    (logs/'result.json').write_text(json.dumps(checks,indent=2)+'\n')
    z=lab/'qtcore-review.zip'
    with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as out:
        for f in logs.rglob('*'):
            if f.is_file(): out.write(f,f.relative_to(lab))
        for f in result.iterdir():
            if f.is_file() and f.suffix in ('.txt','.sha256'): out.write(f,f.relative_to(lab))
    print(z,sha(z)); print(json.dumps(checks,indent=2))
    if not checks['manual_gui_confirmation']: sys.exit(1)
if __name__=='__main__': main()
