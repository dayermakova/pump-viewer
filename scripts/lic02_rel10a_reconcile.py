#!/usr/bin/env python3
"""REL-1.0-A: reconcile the exact reviewed candidate, never authorize distribution.
Uses previous LIC-02 patch helpers. All output is outside the source tree.
"""
from __future__ import annotations
import argparse, collections, hashlib, json, os, posixpath, re, shutil, tarfile, urllib.request, zipfile
from pathlib import Path, PurePosixPath
from lic02_rel10a import ROOT, Evidence, EXPECTED, BASE, FLAGS, generate, newdir, sha, safe, dump, now

EXTRA = '513d04dc55f27bd2828d89ac8babe805f3b677307d71e2a1420834fbabfa2cc9'
SOURCE = '0fb87857dd560bb956b8357eb7b7f2c208895355a81fa500a906e171e89630c1'
WHEEL = 'aa2cd334e81f97258746c656e456305937efece8b5d774505b7a37545a843a61'
PYOBJC_SHA = 'fd73c9020389c325d2045992134a8d89f8f554b46084c8ff36fe05a54bc9996e'
PYOBJC_URL = 'https://files.pythonhosted.org/packages/36/5f/b14b6b66a38f628af7a0983728f8d7360f17b68075bcd86631872aa7bb71/pyobjc_core-13.1.tar.gz'
QT_ARCHIVE = 'qt-everywhere-src-6.12.0.tar.xz'
PYSIDE_ARCHIVE = 'pyside-setup-everywhere-src-6.12.0.tar.xz'
VTK_ARCHIVE = 'VTK-9.7.2.tar.gz'


def require(ok, message):
    if not ok: raise ValueError(message)


def checked_zip(path, expected):
    require(sha(path)==expected, f'Unexpected evidence ZIP: {path.name}')
    z=zipfile.ZipFile(path)
    require(len(z.namelist())==len(set(z.namelist())), 'Duplicate ZIP member')
    for n in z.namelist(): safe(n)
    require(z.testzip() is None, 'CRC error in evidence')
    return z


def obj(z, name): return json.loads(z.read(name))


def put(stage, rel, content):
    path=stage/str(safe(rel)); require(bool(content), f'Empty notice: {rel}')
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists(): require(path.read_bytes()==content, f'Conflicting notice: {rel}')
    else: path.write_bytes(content)
    return rel


def uuid(x): return re.findall(r'^\s*uuid\s+(\S+)',x,re.M)


def classify(e, extra, inv):
    checks=obj(extra,'source-file-checks.json'); native=obj(extra,'native-load-evidence.json')
    require(len(native)==585, 'Native count mismatch')
    native_index={r['path']:r for r in e.obj('bundle/native-index.json')}
    require(set(native_index)=={r['path'] for r in native}, 'Native set mismatch')
    by_uuid=collections.defaultdict(list)
    for r in checks:
        for u in r.get('source_uuid') or []: by_uuid[u].append(r)
    mapped=[]
    for r in native:
        path=r['path']; require(r['sha256']==native_index[path]['sha256'], f'Native hash differs: {path}')
        require(r['dependencies']['returncode']==r['load_commands']['returncode']==0, f'otool failed: {path}')
        uuids=uuid(r['load_commands']['stdout']); require(len(uuids)==1, f'Unexpected UUID: {path}')
        matching=by_uuid[uuids[0]]
        claims=sorted({c['name']+' '+c['version'] for s in matching for c in s['record_claims'] if c['matches'] is True}|{c for s in matching for c in s['conda_claims']})
        if path=='Contents/MacOS/PumpViewer':
            require(not claims, 'Unexpected executable claims'); owner='Pump Viewer MIT + PyInstaller 6.16.0 bootloader exception'
            basis='COLLECT EXECUTABLE; not a separately matched upstream wheel binary'
        else:
            require(len(claims)==1, f'Native unresolved/ambiguous: {path} {claims}'); owner=claims[0]
            basis='LC_UUID + installed RECORD digest' if any(s['record_claims'] for s in matching) else 'LC_UUID + conda installed file ownership'
        links=[l.strip().split(' (compatibility version',1)[0] for l in r['dependencies']['stdout'].splitlines()[1:] if l.startswith((' ','\t'))]
        require(all(not l.startswith('/') or l.startswith(('/System/Library/','/usr/lib/')) for l in links), f'Non-system absolute dependency: {path}')
        mapped.append(dict(path=path,sha256=r['sha256'],uuid=uuids[0],owner=owner,basis=basis,dependencies=links))
    ix={(r['destination'],r['type']):r for r in checks}
    unmatched=[]; conda=collections.defaultdict(list)
    for r in inv['unmatched_toc_entries']:
        d,t=r['destination'],r['type']; s=ix.get((d,t)); owner=None; note=None
        if s and s['conda_claims']:
            require(len(s['conda_claims'])==1,'Ambiguous conda claim'); owner=s['conda_claims'][0]; note='Installed conda manifest'
            conda[owner].append(dict(kind=r['kind'],destination=d,type=t))
        elif t=='SYMLINK': owner='alias'; note='PyInstaller symbolic link; not independent code or licence'
        elif t=='PYMODULE' and s is None and r.get('source_basename')=='-': owner='namespace'; note='Namespace package; no independent source file'
        elif d=='PumpViewer': owner='PyInstaller bootloader and application'; note='Executable packaging'
        elif d=='base_library.zip': owner='CPython standard library'; note='Generated archive; CPython notice applies'
        elif d=='pump_viewer_assets/fonts/DejaVuSans.ttf': owner='DejaVu Sans'; note='Matched repository font hash'
        elif d=='PySide6' and s:
            require(any(c['name']=='PySide6_Essentials' and c['matches'] is True for c in s['record_claims']), 'PySide6 common initializer missing exact claim')
            owner='PySide6_Essentials 6.12.0'; note='Shared initializer; identical RECORD claims from metapackage and addons do not establish inclusion of other modules'
        elif s and d.startswith('pump_viewer') and t=='PYMODULE': owner='Pump Viewer MIT'; note='Application source module'
        else: raise ValueError(f'Unresolved TOC: {d} {t}')
        unmatched.append(dict(kind=r['kind'],destination=d,type=t,owner=owner,basis=note))
    require(len(unmatched)==811,'TOC count mismatch')
    return mapped,unmatched,conda,checks


def source_chain(e, source, wheel, source_dir):
    receipt=obj(source,'receipt.json'); historical=obj(source,'historical/THIRD_PARTY_SOURCE_MANIFEST.json')
    expected=dict((name,h) for h,name in (line.split() for line in (ROOT/'licensing_templates/historical-source-sha256.txt').read_text().splitlines()))
    require(receipt['source_asset_sha256']==expected,'Source receipt mismatch')
    log=source.read('source-verification.log').decode()
    require('PASS anonymous source asset download and historical SHA256 comparison' in log,'Anonymous verification absent')
    for name,digest in expected.items():
        require(f'{name}: OK' in log and sha(source_dir/name)==digest, f'Source asset not verified: {name}')
    require(historical['source_correspondence_decision']['decision']=='ACCEPT_DOCUMENTED_UPSTREAM_SOURCE_CHAIN_WITH_DISCLOSED_BUILD_CORRESPONDENCE_LIMITATION','Historical chain decision changed')
    w=obj(wheel,'wheel-comparisons.json'); require(w['candidate_evidence_sha256']==EXPECTED,'Wheel evidence candidate mismatch')
    stats={}
    for p in w['packages']:
        require(len(p['wheels'])==1 and p['download_returncode']==0, 'Wheel missing or ambiguous: '+p['name'])
        x=p['wheels'][0]; n=len(x['checks']); require(x['pypi_digest_matches'] and x['same_tags'] and x['record_matches']==x['member_hash_matches']==n and x['native_uuid_matches']==x['native_uuid_checks'], 'Wheel identity failure: '+p['name'])
        stats[p['name']]={'version':p['version'],'wheel':x['filename'],'sha256':x['sha256'],'record_checks':n,'native_uuid_checks':x['native_uuid_checks']}
    require(set(stats)=={'certifi','pillow','pyobjc-core','pyobjc-framework-Cocoa','PySide6_Essentials','shiboken6','vtk'} and sum(x['native_uuid_checks'] for x in stats.values())==444,'Unexpected wheel scope')
    cacert=next(r for r in e.obj('bundle/inventory.json') if r['path']=='Contents/Resources/certifi/cacert.pem')
    with tarfile.open(source_dir/'certifi-2026.11.20.tar.gz','r:*') as tar:
        members=[m for m in tar if m.isfile() and m.name.endswith('/certifi/cacert.pem')]
        require(len(members)==1,'Certifi source data missing')
        require(hashlib.sha256(tar.extractfile(members[0]).read()).hexdigest()==cacert['sha256'],'Certifi actual data differs')
    return {'historical_basis':historical['source_correspondence_decision']['decision'],'anonymous_verification_log':log,'assets':expected,'wheel_checks':stats,'certifi_data_sha256':cacert['sha256'],'limitations':historical['source_correspondence_decision']['limitations'],'application_source_publication_required_before_binary':BASE}


def notice_name(p):
    b=PurePosixPath(p).name.lower()
    return bool(re.match(r'^(license|licence|copying|copyright|notice|authors|credits|legal|patents)([._-]|$)',b) or b in ('ftl.txt','gplv2.txt','readme.ijg','readme.txt','readme','readme.md','qt_attribution.json','qt_attributions.json','reuse.toml','license'))


def copy_source_notices(stage, source, srcdir):
    """Conservative selected source notice set; not a claim that every optional item ships."""
    groups=collections.defaultdict(list); attribution_refs={}; unresolved=[]
    for n in source.namelist():
        if not n.startswith('candidate-notices/') or n.endswith('/'): continue
        _, archive, rel=n.split('/',2); parts=PurePosixPath(rel).parts
        if archive==QT_ARCHIVE:
            # Runtime Qt module source and licence catalogues; examples/test data excluded.
            if any(x in parts for x in ('examples','tests','doc','docs','benchmarks')): continue
            if len(parts)>2 and parts[1] not in ('LICENSES','qtbase','qtdeclarative','qtsvg'): continue
            group='qt/Qt-6.12.0'
        elif archive==PYSIDE_ARCHIVE:
            if any(x in parts for x in ('examples','tests','shiboken6_generator')): continue
            group='qt/PySide-Shiboken-6.12.0'
        elif archive==VTK_ARCHIVE:
            if any(x in parts for x in ('Examples','Testing','Utilities/Doxygen')): continue
            group='native/VTK-9.7.2'
        else: continue
        data=source.read(n); dest='LICENSES/'+group+'/'+rel
        groups[group].append(put(stage,dest,data))
        if archive in (QT_ARCHIVE,PYSIDE_ARCHIVE) and PurePosixPath(rel).name in ('qt_attribution.json','qt_attributions.json'):
            try: raw=json.loads(data,strict=False)
            except (ValueError,TypeError): unresolved.append({'attribution':rel,'reason':'JSON parse failure'}); continue
            for row in raw if isinstance(raw,list) else [raw]:
                if not isinstance(row,dict): continue
                for key in ('LicenseFile','LicenseFiles'):
                    values=row.get(key) or []
                    for v in values if isinstance(values,list) else [values]:
                        if not isinstance(v,str): unresolved.append({'attribution':rel,'reason':'Unsupported licence reference'}); continue
                        target=posixpath.normpath(posixpath.join(posixpath.dirname(rel),v))
                        safe(target); attribution_refs[(archive,target)]=(group,rel,row.get('Name'))
    # Collect referenced files omitted by the old filename filter, and extra VTK vendor
    # text such as FTL.TXT and IJG README. Read verified archives; no source code executes.
    for archive,group in ((QT_ARCHIVE,'qt/Qt-6.12.0'),(PYSIDE_ARCHIVE,'qt/PySide-Shiboken-6.12.0'),(VTK_ARCHIVE,'native/VTK-9.7.2')):
        refs={p for a,p in attribution_refs if a==archive}
        with tarfile.open(srcdir/archive,'r|*') as tar:
            for m in tar:
                if not m.isfile() or not 0<m.size<=2*1024*1024: continue
                rel=m.name; parts=PurePosixPath(rel).parts
                extra=(archive==VTK_ARCHIVE and len(parts)>2 and parts[1]=='ThirdParty' and notice_name(rel))
                # Preserve actual FTL and related texts even when source notice extractor missed their filenames.
                if not (rel in refs or extra): continue
                stream=tar.extractfile(m); require(stream is not None,'Cannot read notice')
                dest='LICENSES/'+group+'/'+str(safe(rel)); groups[group].append(put(stage,dest,stream.read()))
        for rel in refs:
            if not (stage/'LICENSES'/group/rel).is_file():
                _, attr, name=attribution_refs[(archive,rel)]
                # Known upstream Wayland appmenu metadata references a missing local
                # licence copy; macOS cocoa does not ship a Wayland plugin. Qt's
                # qtbase licence catalog has the exact LGPL-2.1-or-later text.
                if archive==QT_ARCHIVE and rel.endswith('/wayland/protocols/appmenu/LGPL-2.1-or-later.txt'):
                    candidates=list((stage/'LICENSES'/group).rglob('LGPL-2.1-or-later.txt'))
                    require(bool(candidates),'LGPL-2.1 text missing')
                    unresolved.append({'attribution':attr,'component':name,'reference':rel,'disposition':'Wayland-only metadata; no Wayland platform plugin in candidate; licence text in Qt catalogue'})
                else: unresolved.append({'attribution':attr,'component':name,'reference':rel,'reason':'Unresolved licence reference'})
    return {k:sorted(set(v)) for k,v in groups.items()},unresolved


def pyobjc_notice(stage, path, fetch):
    if not path.exists():
        require(fetch,'Provide PyObjC 13.1 source archive or use --fetch-pyobjc')
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(path.suffix+'.partial')
        with urllib.request.urlopen(PYOBJC_URL,timeout=60) as r, tmp.open('xb') as f: shutil.copyfileobj(r,f)
        require(sha(tmp)==PYOBJC_SHA,'PyObjC sdist checksum mismatch'); tmp.rename(path)
    require(sha(path)==PYOBJC_SHA,'PyObjC sdist checksum mismatch')
    notices=[]
    with tarfile.open(path,'r:*') as tar:
        for m in tar:
            p=PurePosixPath(m.name)
            if m.isfile() and 0<m.size<2*1024*1024 and len(p.parts)==2 and notice_name(m.name) and not p.name.lower().startswith('readme'):
                notices.append(put(stage,'LICENSES/python/030-pyobjc-core/source-'+p.name,tar.extractfile(m).read()))
    require(any('license' in n.lower().split('/')[-1] for n in notices),'PyObjC source LICENSE not found')
    return notices


def conda_notices(stage, extra, claims):
    rows=[]
    for key, entries in sorted(claims.items()):
        record=obj(extra,'conda/'+key+'/record.json'); notices=[]
        for n in extra.namelist():
            if n.startswith('conda/'+key+'/') and '/info/licenses/' in n and not n.endswith('/'):
                data=extra.read(n)
                if data: notices.append(put(stage,'LICENSES/native/conda/'+key+'/'+n.split('/info/licenses/',1)[1],data))
        if record['name']=='libsqlite':
            # The exact conda recipe records SQLite as blessing/public domain. No
            # fabricated licence text; preserve that upstream package record and URL.
            recipe=next(n for n in extra.namelist() if n.startswith('conda/'+key+'/') and n.endswith('/info/recipe/meta.yaml'))
            notices.append(put(stage,'LICENSES/native/conda/'+key+'/conda-recipe.yaml',extra.read(recipe)))
            notices.append(put(stage,'LICENSES/native/conda/'+key+'/PUBLIC-DOMAIN-NOTE.txt',b'SQLite upstream dedication: https://www.sqlite.org/copyright.html\nThe exact conda package recipe declares blessing and public domain. No new licence is asserted here.\n'))
        require(notices,'Missing conda licence: '+key)
        rows.append(dict(name=record['name'],version=record['version'],origin=record['url'],license_expression=record.get('license','See original licence'),shipped_paths_or_PYZ_modules=entries,notice_files=sorted(set(notices)),review_state='CONDA_OWNERSHIP_RECONCILED',review_evidence='Exact conda manifest and LC_UUID for native files; cache notice texts'))
    return rows


def source_snapshot(checks):
    missing=[]; count=0
    for s in checks:
        if s['type']!='PYMODULE' or not s['destination'].startswith('pump_viewer'): continue
        marker='/src/pump_viewer/'
        if marker not in s['source']: continue
        rel='src/pump_viewer/'+s['source'].split(marker,1)[1]
        f=ROOT/str(safe(rel)); count+=1
        if not f.is_file() or sha(f)!=s['sha256']: missing.append(rel)
    return {'application_module_hashes_checked':count,'differences':missing,'reported_commit':BASE,'git_commit_verified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('evidence','extra','source-review','wheel-review','sources','out'):
        p.add_argument('--'+name,required=True,type=Path)
    p.add_argument('--pyobjc-source',required=True,type=Path); p.add_argument('--fetch-pyobjc',action='store_true')
    a=p.parse_args(); e=Evidence(a.evidence); ex=checked_zip(a.extra,EXTRA); sr=checked_zip(a.source_review,SOURCE); wh=checked_zip(a.wheel_review,WHEEL)
    require(obj(ex,'summary.json')['evidence_sha256']==EXPECTED,'Extra evidence candidate differs')
    chain=source_chain(e,sr,wh,a.sources)
    out=newdir(a.out); generate(e,out); stage=out/'stage'; path=stage/'THIRD_PARTY_INVENTORY.json'; inv=json.loads(path.read_text())
    native,aliases,claims,checks=classify(e,ex,inv)
    snapshot=source_snapshot(checks); require(snapshot['application_module_hashes_checked']>100 and not snapshot['differences'],'Application source module hash mismatch; see exact candidate source')
    groups,unresolved=copy_source_notices(stage,sr,a.sources)
    core=pyobjc_notice(stage,a.pyobjc_source,a.fetch_pyobjc)
    conda=conda_notices(stage,ex,claims)
    mapped=inv['candidate_component_mapping']; by_name={r['name']:r for r in mapped}
    by_name['pyobjc-core']['notice_files']+=core
    for name in ('PySide6_Essentials','shiboken6'):
        by_name[name]['notice_files']+=groups['qt/PySide-Shiboken-6.12.0']
    by_name['PySide6_Essentials']['notice_files']+=groups['qt/Qt-6.12.0']
    by_name['PySide6_Essentials']['shipped_paths_or_PYZ_modules'].append({'kind':'PYZ','destination':'PySide6','type':'PYMODULE'})
    by_name['vtk']['notice_files']+=groups['native/VTK-9.7.2']
    # Pillow's exact wheel licence includes the bundled codec/library notices.
    pillow=next(n for n in wh.namelist() if n.startswith('notices/020-pillow/') and n.endswith('/LICENSE'))
    by_name['pillow']['notice_files'].append(put(stage,'LICENSES/native/Pillow-13.0.0-wheel-LICENSE',wh.read(pillow)))
    require(all(r['notice_files'] for r in mapped),'A Python component lacks a notice')
    for r in mapped:
        r['notice_files']=sorted(set(r['notice_files'])); r['review_state']='NOTICE_MAPPING_RECONCILED_PENDING_FINAL_REVIEW'
    for r in mapped+conda:
        require(all((stage/n).is_file() and (stage/n).stat().st_size>0 for n in r['notice_files']),f'Empty or missing notice ref: {r["name"]}')
    # A recorded public source verification applies to exact third-party source assets;
    # it is not vendor attestation, and it does not publish the app's local source revision.
    chainpath=put(stage,'LICENSES/source-access/verified-upstream-chain.json',(json.dumps(chain,indent=2)+'\n').encode())
    put(stage,'LICENSES/source-access/historical-source-manifest.json',sr.read('historical/THIRD_PARTY_SOURCE_MANIFEST.json'))
    put(stage,'LICENSES/source-access/build-record-gaps.md',sr.read('build-materials/BUILD_RECORD_GAPS.md'))
    inv.update(native_files=native, reconciled_toc=aliases, candidate_component_mapping=mapped+conda, unmatched_toc_entries=[], source_access=chainpath, source_snapshot=snapshot, attribution_reference_review=unresolved)
    inv['stage9k_pending']=['Complete and review source notice extraction and actual embedded-code coverage (including FTL, Eigen, GL2PS, Qt attribution scope).','Source-modified QtCore replacement and GUI evidence on exact candidate.','Owner confirmation, exact application source release and final package audit.']
    dump(path,inv)
    review=json.loads((stage/'review.json').read_text()); review.update(source_correspondence_and_access_verified=True, evidence='REL-1.0-A exact archives reviewed: anonymous access + historical hashes + accepted documented upstream source chain, limitations retained. This flag covers third-party source access engineering criterion, not vendor build attestation or publication of application source.'); dump(stage/'review.json',review)
    # Updated texts remain explicitly local and do not claim approval.
    for n in ('THIRD_PARTY_LICENSES.md','LGPL_SOURCE_ACCESS.md','LGPL_REPLACEMENT_GUIDE.md','LIC02_VERIFICATION.md'):
        shutil.copyfile(ROOT/'licensing_templates/rel10a-reconciled'/n,stage/n)
    summary={'candidate':BASE,'native_total':len(native),'native_owner_counts':dict(collections.Counter(r['owner'] for r in native)),'previously_unmatched_toc':len(aliases),'toc_owner_counts':dict(collections.Counter(r['owner'] for r in aliases)),'unclassified_native':0,'unclassified_toc':0,'package_rows':len(mapped)+len(conda),'missing_notice_references':unresolved,'notice_files':sum(f.is_file() for f in (stage/'LICENSES').rglob('*')),'source_snapshot':snapshot,'source_chain':chain,'review_flags':{k:review[k] for k in FLAGS},'remaining':['Review selected upstream and embedded notice set, including attribution exceptions','Complete native QtCore replacement test and manual GUI report','Owner approval and publish exact app source; freeze and final audit only after technical review']}
    dump(out/'reconciliation-summary.json',summary)
    (out/'STAGE_SHA256SUMS.txt').write_text(''.join(f'{sha(f)}  {f.relative_to(stage).as_posix()}\n' for f in sorted(stage.rglob('*')) if f.is_file()),encoding='ascii')
    print(json.dumps({k:summary[k] for k in ('native_total','unclassified_native','unclassified_toc','package_rows','missing_notice_references','notice_files','review_flags')},indent=2)); print('REVIEW_PENDING:',stage)

if __name__=='__main__': main()
