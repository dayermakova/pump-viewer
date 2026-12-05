#!/usr/bin/env python3
"""Evidence reconciliation and LOCAL ONLY packaging. Never approves LIC-02."""
from __future__ import annotations
import argparse, ast, collections, datetime, email, hashlib, json, os, platform, re, shutil, subprocess, zipfile
from pathlib import Path, PurePosixPath
ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'LIC02-evidence/'
EXPECTED = '43abaf85966e370aab042684f82442e01b997eb10db2cb700eb8f17506cf6693'
BASE = 'eeb3c017352e9edb5987e75701cf574318ef08e5'
FLAGS = ('owner_licence_approved','owner_adhoc_distribution_approved','notice_mapping_reviewed','native_and_embedded_components_reviewed','source_correspondence_and_access_verified','lgpl_rights_preserved','modified_library_test_ready')
SOURCE_URL = 'https://github.com/dayermakova/pump-viewer/releases/download/third-party-sources-v1.0.0/'
NOTICE = re.compile(r'(?i)^(?:licen[cs]e|copying|notice|copyright|authors)(?:[._-]|$)')
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def dump(p,x): p.write_text(json.dumps(x,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def safe(s):
    p=PurePosixPath(s)
    if p.is_absolute() or '..' in p.parts or '\\' in s: raise ValueError(f'unsafe relative path {s!r}')
    return p
class Evidence:
    def __init__(self,path):
        if sha(path)!=EXPECTED: raise ValueError('Not the reviewed REL-1.0-A evidence ZIP')
        self.z=zipfile.ZipFile(path)
        names=self.z.namelist()
        if len(names)!=len(set(names)): raise ValueError('Duplicate ZIP entry')
        for n in names: safe(n)
        for line in self.text('EVIDENCE_SHA256SUMS.txt').splitlines():
            digest,rel=line.split('  ',1)
            if hashlib.sha256(self.read(rel)).hexdigest()!=digest: raise ValueError(f'Evidence hash mismatch: {rel}')
    def read(self,s): return self.z.read(PREFIX+str(safe(s)))
    def text(self,s): return self.read(s).decode('utf-8')
    def obj(self,s): return json.loads(self.read(s))
    def names(self,p): return [n[len(PREFIX):] for n in self.z.namelist() if n.startswith(PREFIX+p) and not n.endswith('/')]
    def toc(self,n): return ast.literal_eval(self.text('build/work/pump_viewer/'+n+'-00.toc'))
def newdir(p):
    p=p.expanduser().resolve()
    if p==ROOT or ROOT in p.parents: raise ValueError('Use an output directory outside the source tree')
    p.mkdir(parents=True,exist_ok=False); return p
def owner_index(e):
    owners=collections.defaultdict(set); meta={}
    for d in e.obj('python/distributions.json'):
        k=d['evidence'].split('/')[-1]; meta[k]=d
        for f in e.obj(d['evidence']+'/files.json'):
            owners[os.path.normpath(f['installed_path'])].add(k)
    return owners,meta
def generate(e, out):
    owners,meta=owner_index(e); rows=collections.defaultdict(list); unmatched=[]
    for kind, entries in [('COLLECT',e.toc('COLLECT')[0]),('PYZ',e.toc('PYZ')[1])]:
        for dest,src,typ in entries:
            if not isinstance(src,str): continue
            keys=sorted(owners.get(os.path.normpath(src),()))
            row={'kind':kind,'destination':dest,'type':typ}
            if len(keys)>1:
                unmatched.append({**row,'ambiguous_record_claims':keys})
            elif keys:
                rows[keys[0]].append(row)
            elif '/site-packages/' in src:
                unmatched.append({**row,'source_relative':src.split('/site-packages/',1)[1]})
            else:
                # Record only basename, not local machine paths.
                unmatched.append({**row,'source_basename':Path(src).name})
    if (ROOT/'LICENSE').read_bytes()!=e.read('source/LICENSE'): raise ValueError('Product LICENSE differs from the evidence snapshot')
    stage=out/'stage'; stage.mkdir(); shutil.copyfile(ROOT/'LICENSE',stage/'LICENSE')
    for p in (ROOT/'licensing_templates').glob('*.md'): shutil.copyfile(p,stage/p.name)
    shutil.copyfile(ROOT/'build/lgpl_replacement_test.sh',stage/'lgpl_replacement_test.sh')
    for p in (ROOT/'licensing_templates/common').iterdir():
        dst=stage/'LICENSES/common'/p.name; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(p,dst)
    mapping=[]
    for k, entries in sorted(rows.items()):
        d=meta[k]; folder=d['evidence']; m=email.message_from_bytes(e.read(folder+'/METADATA'))
        notices=[]
        for n in e.names(folder+'/notices/'):
            base=Path(n).name; original=re.sub(r'^\d+-','',base)
            if not re.search(r'(?i)licen[cs]e|copying|notice|copyright|authors',original) or original.lower().endswith(('.py','.pyc','.so','.dylib')): continue
            dest=stage/'LICENSES/python'/k/base; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(e.read(n)); notices.append(dest.relative_to(stage).as_posix())
        expr=str(m.get('License-Expression') or m.get('License') or 'NOASSERTION')
        if '\n' in expr or len(expr)>250: expr='See original METADATA; not normalized'
        mapping.append({'name':d['name'],'version':d['version'],'origin':'Installed distribution RECORD path matched to PyInstaller TOC; not a verified wheel identity','license_expression':expr,'shipped_paths_or_PYZ_modules':entries,'notice_files':notices,'review_state':'CANDIDATE_NOT_REVIEWED','review_evidence':'REL-1.0-A evidence SHA256 '+EXPECTED})
    for n in e.names('bundle/notices/'):
        rel=n.removeprefix('bundle/notices/'); dst=stage/'LICENSES/bundle'/str(safe(rel)); dst.parent.mkdir(parents=True,exist_ok=True); dst.write_bytes(e.read(n))
    # The application font's actual bytes can be matched against the source asset.
    font=ROOT/'assets/fonts/DejaVuSans.ttf'; font_notice=ROOT/'assets/fonts/LICENSE-DejaVu.txt'
    font_rows=[r for r in e.obj('bundle/inventory.json') if r['type']=='file' and r['path'].endswith('/DejaVuSans.ttf')]
    font_match=font.is_file() and font_notice.is_file() and any(r['sha256']==sha(font) for r in font_rows)
    if font_match:
        dst=stage/'LICENSES/fonts/LICENSE-DejaVu.txt'; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(font_notice,dst)
    native_owner={entry['destination']: (meta[k]['name'],meta[k]['version']) for k, entries in rows.items() for entry in entries if entry['kind']=='COLLECT' and entry['type'] in ('EXTENSION','BINARY')}
    native=[]; patterns=re.compile(r'(?i)(qtpdf|qtwebengine|pdfium|libreadline|libavcodec|libavformat|libavutil|libimagequant|libfribidi|qtvirtualkeyboard|qtdatavisualization|qtcharts)')
    hits=[]
    for x in e.obj('bundle/native-index.json'):
        txt=e.text(x['evidence']+'/otool-L.stdout.txt'); arch=e.text(x['evidence']+'/lipo.stdout.txt').strip()
        # collector on case-insensitive APFS wrote -l over -L: retain LC_LOAD_* names and UUID.
        raw_links=re.findall(r'^\s*name\s+(.*?)\s+\(offset\s+\d+\)',txt,re.M)
        links=[('<non-system absolute path>/'+Path(x).name if x.startswith('/') and not x.startswith(('/usr/lib/','/System/Library/')) else x) for x in raw_links]
        uuids=re.findall(r'^\s*uuid\s+(\S+)',txt,re.M)
        rel=x['path'].removeprefix('Contents/Frameworks/').replace('__dot__','.')
        owner=native_owner.get(rel)
        r={'path':x['path'],'sha256':x['sha256'],'architecture':arch,'load_command_names':links,'uuid':uuids,'record_path_owner':owner,'mapping_status':'PACKAGE_PATH_MATCH_NOT_EMBEDDED_LICENSE_REVIEW' if owner else 'UNRESOLVED_NATIVE_OR_BOOTLOADER'}
        native.append(r)
        for s in [x['path'],*links]:
            if patterns.search(s): hits.append({'path':x['path'],'hit':s})
    inv={'review_status':'REVIEW_PENDING','candidate_evidence_sha256':EXPECTED,'product_source_commit_reported':BASE,'native_files':native,'application_font_notice_matched':font_match,'path_or_link_policy_hits':hits,'candidate_component_mapping':mapping,'unmatched_toc_entries':unmatched,'stage9k_pending':['Review native and embedded notices including Miniforge, Qt, VTK/Viskores, Pillow; resolve unmatched TOC entries','Verify source correspondence and anonymous downloads','Test modified QtCore on exact candidate','Review owner decisions and final package']}
    dump(stage/'THIRD_PARTY_INVENTORY.json',inv)
    dump(stage/'review.json',{'status':'REVIEW_PENDING','reviewer':'','date':'','evidence':'REL-1.0-A evidence '+EXPECTED,**dict.fromkeys(FLAGS,False),'owner_adhoc_distribution_approved':True,'files_sha256':{}})
    dump(out/'inventory-summary.json',{'components_with_record_matches':len(mapping),'without_collected_notices':[r['name'] for r in mapping if not r['notice_files']],'unmatched_toc_entries':len(unmatched),'native_files':len(native),'native_with_record_owner':sum(bool(x['record_path_owner']) for x in native),'native_without_record_owner':sum(not x['record_path_owner'] for x in native),'qt_frameworks':sorted({x['path'].split('.framework')[0].split('/')[-1] for x in native if '.framework' in x['path']}),'policy_hits':hits})
    print('Draft stage:',stage,'(REVIEW_PENDING; not accepted by build/lic02.py)')
def verify_app(e,app):
    expected={r['path']:r for r in e.obj('bundle/inventory.json')}; actual={}
    for d,dirs,files in os.walk(app,followlinks=False):
        for n in dirs+files:
            p=Path(d)/n; rel=p.relative_to(app).as_posix()
            if p.is_symlink(): actual[rel]={'type':'symlink','target':os.readlink(p)}
            elif p.is_file(): actual[rel]={'type':'file','sha256':sha(p),'size':p.stat().st_size,'mode':oct(p.stat().st_mode & 0o7777)}
    if set(expected)!=set(actual): raise ValueError('App file/link set differs from evidence')
    for k,v in actual.items():
        if any(expected[k].get(a)!=b for a,b in v.items()): raise ValueError('App differs from evidence: '+k)
    print('Exact file/link inventory matches evidence')
def run(*args,log=None):
    p=subprocess.run([str(a) for a in args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=False)
    if log: Path(log).write_bytes(p.stdout)
    if p.returncode: raise RuntimeError(f'{args[0]} failed: {p.stdout.decode(errors="replace")[-2000:]}')
    return p.stdout.decode(errors='replace')
def package(e,app,stage,out):
    if platform.system()!='Darwin' or platform.machine()!='arm64': raise ValueError('Native arm64 macOS required')
    verify_app(e,app); run('/usr/bin/codesign','--verify','--deep','--strict',app,log=out/'original-codesign.log')
    # A fresh copy of the exact evidence app; not a fresh binary build.
    root=out/'image-root'; root.mkdir(); copy=root/'PumpViewer.app'; run('/usr/bin/ditto',app,copy)
    verify_app(e,copy)
    (root/'READ ME - LOCAL ONLY.txt').write_text('Pump Viewer 0.10.0 beta - LIC-02 local evaluation only. DO NOT DISTRIBUTE.\nDraft notices are in PumpViewer.app/Contents/Resources/PumpViewerLicensing.\nMIT applies to application source only; third-party terms remain in effect.\n',encoding='utf-8')
    res=copy/'Contents/Resources'; target=res/'PumpViewerLicensing'
    if target.exists() or target.is_symlink(): raise ValueError('Existing licensing payload')
    review=json.loads((stage/'review.json').read_text())
    if review.get('status')!='REVIEW_PENDING': raise ValueError('Local packaging requires pending stage')
    if any(p.is_symlink() for p in stage.rglob('*')): raise ValueError('Stage contains symlinks')
    inv=json.loads((stage/'THIRD_PARTY_INVENTORY.json').read_text())
    if inv.get('candidate_evidence_sha256')!=EXPECTED: raise ValueError('Wrong draft candidate')
    shutil.copytree(stage,target,ignore=shutil.ignore_patterns('review.json'))
    hashes={p.relative_to(target).as_posix():sha(p) for p in sorted(target.rglob('*')) if p.is_file()}
    m=json.loads((res/'build-manifest.json').read_text()); m.update({'candidate':'REL-1.0-A LIC-02 LOCAL ONLY','source_commit_reported':BASE,'source_commit_verified':False,'original_evidence_sha256':EXPECTED,'lic02':{'status':'REVIEW_PENDING','binary_redistribution':False,'payload_sha256':hashes},'signing':'ad-hoc planned','distribution':'LOCAL VALIDATION ONLY — DO NOT DISTRIBUTE'})
    dump(res/'build-manifest.json',m)
    run('/usr/bin/codesign','--force','--sign','-','--timestamp=none',copy)
    run('/usr/bin/codesign','--verify','--deep','--strict',copy,log=out/'codesign.log')
    details=run('/usr/bin/codesign','-dv','--verbose=4',copy,log=out/'codesign-details.log')
    if 'Signature=adhoc' not in details: raise ValueError('Expected ad-hoc signature')
    dmg=out/'PumpViewer-0.10.0-beta-LIC02-LOCAL-ONLY-arm64.dmg'
    run('/usr/bin/hdiutil','create','-volname','Pump Viewer LOCAL ONLY','-srcfolder',root,'-format','UDZO',dmg,log=out/'dmg-create.log')
    run('/usr/bin/hdiutil','verify',dmg,log=out/'dmg-verify.log')
    mount=out/'mount'; mount.mkdir(); run('/usr/bin/hdiutil','attach','-nobrowse','-readonly','-mountpoint',mount,dmg,log=out/'dmg-attach.log')
    try:
        mounted=mount/'PumpViewer.app'; run('/usr/bin/codesign','--verify','--deep','--strict',mounted,log=out/'mounted-codesign.log')
        if sha(mounted/'Contents/Resources/build-manifest.json')!=sha(res/'build-manifest.json'): raise ValueError('Manifest differs in DMG')
        for rel,h in hashes.items():
            if sha(mounted/'Contents/Resources/PumpViewerLicensing'/rel)!=h: raise ValueError('Notice mismatch '+rel)
    finally: run('/usr/bin/hdiutil','detach',mount,log=out/'dmg-detach.log')
    m['signing']='ad-hoc verified'; m['artifact']={'name':dmg.name,'size_bytes':dmg.stat().st_size,'sha256':sha(dmg)}; m['internal_manifest_sha256']=sha(res/'build-manifest.json'); m['dmg_verification']='PASS'
    verify_app(e,app)
    dump(out/'build-manifest.json',m); (out/'SHA256SUMS.txt').write_text(f"{m['artifact']['sha256']}  {dmg.name}\n{sha(out/'build-manifest.json')}  build-manifest.json\n",encoding='ascii')
    print('LOCAL ONLY:',dmg)
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['prepare','package']); p.add_argument('--evidence',required=True,type=Path); p.add_argument('--out',required=True,type=Path); p.add_argument('--app',type=Path); p.add_argument('--stage',type=Path); a=p.parse_args(); e=Evidence(a.evidence)
    for input_dir in (a.app,a.stage):
        if input_dir and a.out.resolve().is_relative_to(input_dir.resolve()): raise ValueError('Output must be outside app and staging inputs')
    out=newdir(a.out)
    if a.action=='prepare': generate(e,out)
    else:
        if not a.app or not a.stage: p.error('package requires --app and --stage')
        package(e,a.app.resolve(),a.stage.resolve(),out)
if __name__=='__main__': main()
