#!/usr/bin/env python3
"""Build, review and package the exact Pump Viewer 1.0.0 macOS candidate.
No network, publication, installation, or modification of the original evidence app.
The existing LIC-02 freeze/check/stage_bundle/verify_bundle gate remains mandatory.
"""
from __future__ import annotations
import argparse
import base64
import csv
import io
import struct
import uuid
import hashlib
import json
import marshal
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import types
import zipfile
from pathlib import Path

from lic02_rel10a import Evidence, EXPECTED, ROOT, FLAGS, newdir, sha, dump, now, safe, verify_app, run
from lic02_rel10a_reconcile import (require, checked_zip, EXTRA, SOURCE, WHEEL, source_chain, classify,
    copy_source_notices, pyobjc_notice, conda_notices, put)
sys.path.insert(0, str(ROOT / 'build'))
import lic02
import rc_tools

EXE = Path('Contents/MacOS/PumpViewer')
QTCORE = Path('Contents/Frameworks/PySide6/Qt/lib/QtCore.framework/Versions/A/QtCore')
RES = Path('Contents/Resources')
TECH = ('notice_mapping_reviewed', 'native_and_embedded_components_reviewed',
        'lgpl_rights_preserved', 'modified_library_test_ready')
APP_VERSION = '1.0.0'
# Exactly these first-party modules may differ from the audited 0.10.x app.
# Both their old and new frozen bodies must match reviewed checkout source.
APPLICATION_CHANGES = {
    'pump_viewer': 'src/pump_viewer/__init__.py',
    'pump_viewer.analysis.particles': 'src/pump_viewer/analysis/particles.py',
}
REVIEWED_BASE = 'e209cf4'
# FIX2 changes release tooling only. The already built FIX1 candidate is
# permitted only with its exact reported build commit and full fingerprint,
# and a clean descendant checkout whose tree differs only in these two files.
FIX1_COMMIT = 'eaa6e416516d56103b52d5a481900854c26a27ff'
FIX1_FINGERPRINT = '0e62c91e0a1bf7ce21465b03015bb1a6ee2e614354425dc9825f48bdbaec0987'
TOOL_ONLY_PATHS = {'scripts/release_100.py', 'RELEASE_1_0_0.md'}
BOOTLOADER_PATH = 'PyInstaller/bootloader/Darwin-64bit/run'
BOOTLOADER_UUID = '624D815B-97B5-35EF-B89C-A65D4F0031F8'
ORIGINAL_EXE_UUID = '7C24E532-BB4E-6B9E-210D-9B650D80A5B4'
FIX1_EXE_UUID = 'A0057009-4415-759A-3067-E80D54E4ED97'
REVIEWED_PACKAGES = {'PyInstaller':'6.16.0','PySide6':'6.12.0','PySide6_Essentials':'6.12.0',
                     'shiboken6':'6.12.0','pyvista':'0.49.2','vtk':'9.7.2','numpy':'2.5.5',
                     'flopy':'3.12.0','matplotlib':'3.11.2','pyvistaqt':'0.14.1','Pillow':'13.0.0'}
OWNER_TEXT = 'I, Daria Ermakova, approve the MIT application licence and distribution of this exact Pump Viewer 1.0.0 macOS arm64 candidate, with third-party terms, corresponding source access and LGPL modification rights preserved.'


def native_mac():
    require(platform.system() == 'Darwin' and platform.machine() == 'arm64', 'Native macOS arm64 required')
    require(sys.version_info[:2] == (3, 13), 'Use the existing Python 3.13 venv')
    require(rc_tools.version() == APP_VERSION and rc_tools.release_channel() == 'stable', 'Wrong source version')


def read_json(p):
    return json.loads(p.read_text(encoding='utf-8'))


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def clean_commit():
    require(git('rev-parse', '--show-toplevel').decode().strip() == str(ROOT), 'Build in the actual Git checkout, not a source archive')
    require(not git('status', '--porcelain', '--untracked-files=normal').strip(), 'Commit the intended source patch first (no push required)')
    subprocess.run([sys.executable, '-B', str(ROOT/'scripts/verify_public_release.py')], cwd=ROOT, check=True)
    return git('rev-parse', 'HEAD').decode().strip()


def candidate_source_commit(app, checkout):
    """Do not relabel a previously frozen application as a new build."""
    meta = read_json(app.parent.parent/'candidate.json')
    require(meta.get('version') == APP_VERSION and meta.get('status') == 'UNAPPROVED_CANDIDATE',
            'Unexpected candidate metadata')
    require(meta.get('packages') == REVIEWED_PACKAGES, 'Candidate package versions differ from reviewed stack')
    actual = object_sha(fingerprint(app))
    require(meta.get('fingerprint_sha256') == actual, 'Candidate changed since build')
    built = meta['source_commit']
    if built != checkout:
        require(built == FIX1_COMMIT and actual == FIX1_FINGERPRINT,
                'Only the exact reported FIX1 candidate can be reused across a tooling commit')
        require(subprocess.run(['git','merge-base','--is-ancestor',built,checkout], cwd=ROOT).returncode == 0,
                'FIX1 build commit is not an ancestor of the review checkout')
        changed = set(git('diff','--no-renames','--name-only','-z',built,checkout,'--').decode().split('\0')) - {''}
        require(changed == TOOL_ONLY_PATHS,
                'FIX1 reuse requires exactly the two release-tool files to differ: '+str(sorted(changed)))
    return built


def fingerprint(app):
    result = {}
    for directory, dirs, files in os.walk(app, followlinks=False):
        for name in sorted(dirs+files):
            p = Path(directory)/name
            rel = p.relative_to(app).as_posix()
            if p.is_symlink():
                result[rel] = {'type':'symlink','target':os.readlink(p)}
            elif p.is_file():
                result[rel] = {'type':'file','sha256':sha(p),'mode':oct(p.stat().st_mode & 0o7777)}
    return result


def object_sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',',':'), ensure_ascii=False).encode()).hexdigest()


def signature(app, log=None):
    run('/usr/bin/codesign','--verify','--deep','--strict',app,log=log)
    detail = run('/usr/bin/codesign','-dv','--verbose=4',app)
    require('Signature=adhoc' in detail, 'Expected ad-hoc signature')


def candidate_version(app):
    info = plistlib.loads((app/'Contents/Info.plist').read_bytes())
    for key, wanted in {'CFBundleShortVersionString':APP_VERSION,'CFBundleVersion':APP_VERSION,
                         'PumpViewerReleaseChannel':'stable','CFBundleIdentifier':'me.dayermakova.pumpviewer',
                         'LSMinimumSystemVersion':'26.0'}.items():
        require(info.get(key)==wanted, f'Wrong bundle metadata: {key}')
    require(run('/usr/bin/lipo','-archs',app/EXE).strip()=='arm64','Wrong architecture')
    require(run(app/EXE,'--version').strip()=='pump-viewer 1.0.0','Wrong frozen CLI version')


def audit(app):
    require(not rc_tools.audit_tree(app), 'Forbidden content in app; inspect rc_tools.audit_tree')
    require(not rc_tools.readline_dependency_hits(app), 'GNU Readline dependency')
    require(not rc_tools.additional_licence_dependency_hits(app), 'Excluded native dependency')


def build(a):
    native_mac(); commit=clean_commit()
    import importlib.metadata as md
    versions=REVIEWED_PACKAGES
    require(sys.version.split()[0]=='3.13.13','Expected reviewed Python 3.13.13')
    for name,wanted in versions.items(): require(md.version(name)==wanted, f'Changed dependency: {name}')
    require(os.environ.get('PV_BUILD_GIS','0')!='1','GIS-enabled build requires separate licensing review')
    out=newdir(a.out)
    env=dict(os.environ,PV_BUILD_GIS='0',PYTHONNOUSERSITE='1')
    env.pop('PYTHONPATH',None)
    with (out/'pyinstaller.log').open('wb') as log:
        subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--clean',
                        '--distpath',str(out/'dist'),'--workpath',str(out/'work'),
                        str(ROOT/'build/pump_viewer.spec')],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    app=out/'dist/PumpViewer.app'; signature(app,out/'codesign.log'); candidate_version(app); audit(app)
    require(clean_commit()==commit,'Source changed during build')
    dump(out/'candidate.json',{'version':APP_VERSION,'source_commit':commit,'fingerprint_sha256':object_sha(fingerprint(app)),
                              'packages':versions,'status':'UNAPPROVED_CANDIDATE','created_utc':now()})
    print('UNAPPROVED candidate:',app,flush=True)


def normalized_code(code):
    if isinstance(code,types.CodeType):
        return code.replace(co_filename='<frozen>',co_consts=tuple(normalized_code(x) for x in code.co_consts))
    return code


def source_code(source):
    # The release tool itself imports future.annotations. Do not accidentally
    # apply that compiler flag to source modules which never requested it.
    return compile(source, '<frozen>', 'exec', dont_inherit=True, optimize=0)


def require_source_code(actual, source, label):
    # PYZReader.extract() in PyInstaller 6.16 already returns a code object.
    require(isinstance(actual, types.CodeType), 'Expected frozen code object: '+label)
    expected = source_code(source)
    require(normalized_code(actual) == normalized_code(expected),
            'Frozen application module differs from reviewed source: '+label)


def compare_archives(old, new):
    # Inspect the frozen Python archive, not just versions from the build venv.
    from PyInstaller.archive.readers import CArchiveReader
    x,y=CArchiveReader(str(old/EXE)),CArchiveReader(str(new/EXE))
    require(set(x.toc)==set(y.toc),'Executable archive member set changed')
    require(x.options==y.options,'Executable runtime options changed')
    pz=[]
    for name in x.toc:
        tx,ty=x.toc[name][-1],y.toc[name][-1]
        require(tx==ty,'Executable archive entry type changed: '+name)
        if tx=='z': pz.append(name); continue
        left,right=x.extract(name),y.extract(name)
        if left!=right and tx in ('s','m','M'):
            require(normalized_code(marshal.loads(left))==normalized_code(marshal.loads(right)),'Executable bootstrap code changed: '+name)
        else:
            require(left==right,'Executable archive content changed: '+name)
    require(len(pz)==1,'Expected one embedded PYZ')
    x,y=x.open_embedded_archive(pz[0]),y.open_embedded_archive(pz[0])
    require(set(x.toc)==set(y.toc),'PYZ member set changed')
    checked=0
    changed=set()
    require(set(APPLICATION_CHANGES)<=set(y.toc), 'Missing reviewed application module')
    for name in sorted(x.toc):
        require(x.toc[name][0]==y.toc[name][0],'PYZ entry type changed: '+name)
        if name in APPLICATION_CHANGES:
            path=APPLICATION_CHANGES[name]
            # e209cf4 is the pre-1.0 local snapshot supplied by the operator.
            # Do not silently substitute the installed editable package.
            require_source_code(x.extract(name), git('show', REVIEWED_BASE+':'+path), 'old '+name)
            require_source_code(y.extract(name), (ROOT/path).read_bytes(), 'new '+name)
            changed.add(name)
            continue
        require(normalized_code(x.extract(name))==normalized_code(y.extract(name)),'Frozen module changed: '+name)
        checked+=1
    require(changed==set(APPLICATION_CHANGES) and checked>100,'Incomplete PYZ comparison')
    return checked


def verified_stock_uuid(e):
    """Anchor the namespace UUID to the exact original PyInstaller RECORD."""
    import importlib.metadata as md
    dist = md.distribution('PyInstaller')
    require(dist.version == '6.16.0', 'Expected PyInstaller 6.16.0')
    record = e.text('python/distributions/028-pyinstaller/RECORD')
    rows = [r for r in csv.reader(io.StringIO(record)) if r and r[0] == BOOTLOADER_PATH]
    require(len(rows) == 1 and len(rows[0]) == 3, 'Original console bootloader RECORD missing')
    _, digest, size = rows[0]
    stock = Path(dist.locate_file(BOOTLOADER_PATH))
    require(stock.is_file() and stock.stat().st_size == int(size), 'Installed console bootloader size differs')
    recorded_digest = 'sha256=' + base64.urlsafe_b64encode(bytes.fromhex(sha(stock))).decode('ascii').rstrip('=')
    require(digest == recorded_digest, 'Installed console bootloader differs from original RECORD')
    text = run('/usr/bin/otool','-arch','arm64','-l',stock)
    identifiers = re.findall(r'^\s*uuid\s+(\S+)',text,re.M)
    require(len(identifiers) == 1 and uuid.UUID(identifiers[0]).hex == uuid.UUID(BOOTLOADER_UUID).hex,
            'Unexpected stock arm64 console bootloader UUID')
    return uuid.UUID(identifiers[0]).bytes, sha(stock)


def expected_exe_uuid(pkg, stock_uuid):
    # PyInstaller v6.16.0, utils/osx.py:update_exe_identifier.
    # Hash the complete PKG including its TOC and cookie, NOT the PYZ alone.
    # This is a raw 16-byte digest, not RFC UUIDv5's version/variant masking.
    h = hashlib.sha1(pkg)
    h.update(stock_uuid)
    return h.digest()[:16]


def executable_parts(path):
    from PyInstaller.archive.readers import CArchiveReader
    reader = CArchiveReader(str(path))
    data = path.read_bytes()
    start,end = reader._start_offset,reader._end_offset
    pkg = reader.raw_pkg_data()
    require(32 <= start < end <= len(data) and data[start:end] == pkg,
            'Invalid embedded PKG bounds')
    return parse_executable(data, start, end)


def parse_executable(data, start, end):
    """Compare all native bytes before PKG; normalize only known build fields.

    Inputs are thin arm64 MH_EXECUTE files with a valid ad-hoc signature
    (verified by codesign at each caller). The PKG is independently parsed by
    PyInstaller. No arbitrary load command, section, relocation, symbol,
    dylib timestamp, data or executable instruction is ignored.
    """
    require(32 <= start < end <= len(data) and end-start >= 88, 'Invalid PKG range')
    magic, cpu, subtype, kind, ncmds, cmdbytes, flags, reserved = struct.unpack_from('<8I',data)
    require(magic == 0xfeedfacf and cpu == 0x0100000c and kind == 2,
            'Expected thin arm64 Mach-O executable')
    limit = 32 + cmdbytes
    require(32 <= limit <= start and 0 < ncmds <= cmdbytes//8, 'Invalid Mach-O load command table')
    cookie = struct.unpack_from('!8sIIII64s',data,end-88)
    require(cookie[0] == b'MEI\x0c\x0b\x0a\x0b\x0e' and cookie[1] == end-start and
            cookie[2]+cookie[3] == cookie[1]-88 and cookie[4] == 313 and bool(cookie[5].rstrip(b'\0')),
            'Invalid PKG cookie or unexpected Python ABI')
    prefix = bytearray(data[:start])
    fields = {}; pos = 32
    for _ in range(ncmds):
        require(pos+8 <= limit, 'Truncated Mach-O load command')
        cmd,size = struct.unpack_from('<II',data,pos)
        require(size >= 8 and size % 8 == 0 and pos+size <= limit, 'Invalid Mach-O load command size')
        if cmd == 0x1b: # LC_UUID
            require(size == 24 and 'uuid' not in fields, 'Invalid LC_UUID')
            fields['uuid'] = data[pos+8:pos+24]
            prefix[pos+8:pos+24] = bytes(16)
        elif cmd == 0x19: # LC_SEGMENT_64
            require(size >= 72, 'Truncated LC_SEGMENT_64')
            name = data[pos+8:pos+24].rstrip(b'\0')
            vmaddr,vmsize,fileoff,filesize = struct.unpack_from('<QQQQ',data,pos+24)
            nsects = struct.unpack_from('<I',data,pos+64)[0]
            require(size == 72+80*nsects, 'Invalid section table')
            if name == b'__LINKEDIT':
                require('linkedit' not in fields and nsects == 0, 'Invalid __LINKEDIT')
                fields['linkedit'] = (vmsize,fileoff,filesize)
                # PyInstaller extends the last segment to contain the PKG.
                # codesign then extends it again to contain the signature.
                prefix[pos+32:pos+40] = bytes(8)
                prefix[pos+48:pos+56] = bytes(8)
            elif filesize:
                require(fileoff+filesize <= start, 'Native segment overlaps PKG')
        elif cmd == 0x2: # LC_SYMTAB
            require(size == 24 and 'symtab' not in fields, 'Invalid LC_SYMTAB')
            fields['symtab'] = struct.unpack_from('<IIII',data,pos+8)
            # PyInstaller extends only the string table size, not its offset.
            prefix[pos+20:pos+24] = bytes(4)
        elif cmd == 0x1d: # LC_CODE_SIGNATURE
            require(size == 16 and 'signature' not in fields, 'Invalid LC_CODE_SIGNATURE')
            fields['signature'] = struct.unpack_from('<II',data,pos+8)
            prefix[pos+8:pos+16] = bytes(8)
        pos += size
    require(pos == limit and set(fields) == {'uuid','linkedit','symtab','signature'},
            'Missing or inconsistent executable load commands')
    vmsize,fileoff,filesize = fields['linkedit']
    symoff,nsyms,stroff,strsize = fields['symtab']
    sigoff,sigsize = fields['signature']
    require(limit <= fileoff <= symoff <= symoff+16*nsyms <= stroff <= start,
            'Unexpected native symbol/string table placement')
    require(end <= stroff+strsize <= sigoff and end <= sigoff and sigsize > 0 and sigoff+sigsize == len(data),
            'Unexpected PKG/string table/signature boundaries')
    require(sigoff-end < 0x4000 and not any(data[end:sigoff]), 'Unexpected payload after PKG')
    require(fileoff+filesize == len(data) and vmsize >= filesize and vmsize-filesize < 0x4000,
            'Invalid __LINKEDIT extent')
    # Validate that the excluded signature range really begins with a code
    # signature SuperBlob; codesign --verify checks its complete content.
    require(sigsize >= 12 and data[sigoff:sigoff+4] == b'\xfa\xde\x0c\xc0',
            'Missing Mach-O code signature SuperBlob')
    blob_length = struct.unpack_from('>I',data,sigoff+4)[0]
    require(12 <= blob_length <= sigsize and not any(data[sigoff+blob_length:]),
            'Invalid code signature extent')
    return {'uuid':fields['uuid'], 'prefix':bytes(prefix), 'pkg':data[start:end],
            'cookie_abi':cookie[4:], 'pkg_offset':start, 'signature_offset':sigoff,
            'signature_size':sigsize}


def compare_bootloader(old, new, e):
    stock,stock_sha = verified_stock_uuid(e)
    x,y = executable_parts(old),executable_parts(new)
    for label,parts in (('original',x),('candidate',y)):
        require(parts['uuid'] == expected_exe_uuid(parts['pkg'],stock),
                label+' executable UUID does not match PyInstaller PKG + audited stock UUID')
    require(x['uuid'] == uuid.UUID(ORIGINAL_EXE_UUID).bytes, 'Original executable UUID differs from evidence')
    require(x['cookie_abi'] == y['cookie_abi'], 'Executable PKG Python ABI changed')
    require(x['prefix'] == y['prefix'], 'Native bootloader differs beyond documented PKG/signature fields')
    for args in (('-s','__TEXT','__text'),('-L',)):
        left=run('/usr/bin/otool','-arch','arm64',*args,old).splitlines()[1:]
        right=run('/usr/bin/otool','-arch','arm64',*args,new).splitlines()[1:]
        require(left and left==right,'Bootloader code or native links changed: '+str(args))
    return {'rule':'PyInstaller 6.16.0 SHA1(complete PKG || stock arm64 UUID)[:16]',
            'stock_uuid':str(uuid.UUID(bytes=stock)).upper(),'stock_sha256':stock_sha,
            'original_uuid':str(uuid.UUID(bytes=x['uuid'])).upper(),
            'candidate_uuid':str(uuid.UUID(bytes=y['uuid'])).upper(),
            'original_pkg_sha256':hashlib.sha256(x['pkg']).hexdigest(),
            'candidate_pkg_sha256':hashlib.sha256(y['pkg']).hexdigest(),
            'normalized_native_prefix_sha256':hashlib.sha256(x['prefix']).hexdigest(),
            'native_prefix_size':x['pkg_offset']}


def compare_executable_seal(before, after):
    """Re-sealing a reviewed candidate may change signature, never PKG/UUID/code."""
    x,y = executable_parts(before),executable_parts(after)
    for key in ('uuid','prefix','pkg','cookie_abi','pkg_offset'):
        require(x[key] == y[key], 'Sealing changed executable beyond signature: '+key)


def compare_base_library(old,new):
    # ZIP metadata may be regenerated; compare actual files and compiled code.
    with zipfile.ZipFile(old) as x, zipfile.ZipFile(new) as y:
        require(len(x.namelist())==len(set(x.namelist())) and len(y.namelist())==len(set(y.namelist())), 'Duplicate stdlib ZIP member')
        require(set(x.namelist())==set(y.namelist()),'Stdlib ZIP member set changed')
        for name in x.namelist():
            a,b=x.read(name),y.read(name)
            if a==b: continue
            require(name.endswith('.pyc') and a[:4]==b[:4] and len(a)>16 and len(b)>16,'Stdlib ZIP member changed: '+name)
            require(normalized_code(marshal.loads(a[16:]))==normalized_code(marshal.loads(b[16:])),'Stdlib compiled code changed: '+name)


def unsigned_digest(p, work):
    # Only for a native file whose signature changed. Never modify inputs.
    target=work/'native-copy'; shutil.copy2(p,target)
    try:
        run('/usr/bin/codesign','--remove-signature',target)
        return sha(target)
    finally: target.unlink(missing_ok=True)


def comparable_path(p):
    parts=Path(p).parts
    return (parts[-2:] != ('_CodeSignature','CodeResources') and
            p not in (EXE.as_posix(),'Contents/Info.plist',(RES/'build-manifest.json').as_posix()))


def compare_bundle(old,new,e):
    verify_app(e,old); signature(old); signature(new); candidate_version(new); audit(new)
    a,b=fingerprint(old),fingerprint(new)
    aa={k:v for k,v in a.items() if comparable_path(k)}
    bb={k:v for k,v in b.items() if comparable_path(k)}
    require(set(aa)==set(bb),'Bundle file/link set changed; separate LIC-02 review required: '+str(sorted(set(aa)^set(bb))[:20]))
    native={r['path'] for r in e.obj('bundle/native-index.json')}
    resign=[]
    with tempfile.TemporaryDirectory(prefix='pv-native-compare-') as tmp:
        for rel in aa:
            if aa[rel]==bb[rel]: continue
            if rel.endswith('/base_library.zip') and aa[rel]['type']==bb[rel]['type']=='file' and aa[rel]['mode']==bb[rel]['mode']:
                compare_base_library(old/rel,new/rel)
                continue
            require(rel in native and aa[rel]['type']==bb[rel]['type']=='file' and aa[rel]['mode']==bb[rel]['mode'], 'Bundle payload changed: '+rel)
            require(unsigned_digest(old/rel,Path(tmp))==unsigned_digest(new/rel,Path(tmp)), 'Native binary differs beyond signature: '+rel)
            resign.append(rel)
    oldinfo=plistlib.loads((old/'Contents/Info.plist').read_bytes()); newinfo=plistlib.loads((new/'Contents/Info.plist').read_bytes())
    for k in ('CFBundleShortVersionString','CFBundleVersion','PumpViewerReleaseChannel'):
        oldinfo.pop(k,None);newinfo.pop(k,None)
    require(oldinfo==newinfo,'Info.plist changed beyond version/channel')
    require(a[EXE.as_posix()]['mode']==b[EXE.as_posix()]['mode'],'Executable permissions changed')
    modules=compare_archives(old,new)
    bootloader=compare_bootloader(old/EXE,new/EXE,e)
    if object_sha(b)==FIX1_FINGERPRINT:
        require(bootloader['candidate_uuid']==FIX1_EXE_UUID,'Reported FIX1 UUID differs')
    return {'compared_payload_entries':len(aa),'bootloader_uuid':bootloader['candidate_uuid'],'bootloader_comparison':bootloader,'signature_only_native_paths':resign,
            'unchanged_pyz_modules':modules,'changed_application_modules':sorted(APPLICATION_CHANGES),
            'original_evidence_sha256':EXPECTED,'candidate_fingerprint_sha256':object_sha(b)}


def checksums(stage, sums):
    expected={}
    for line in sums.read_text(encoding='ascii').splitlines():
        digest, rel=line.split('  ',1); rel=str(safe(rel))
        require(rel not in expected and re.fullmatch('[a-f0-9]{64}',digest),'Malformed stage checksum list')
        expected[rel]=digest
    actual={p.relative_to(stage).as_posix():sha(p) for p in stage.rglob('*') if p.is_file()}
    require(not any(p.is_symlink() for p in stage.rglob('*')) and expected==actual,'Reconciled stage checksum mismatch')


def check_qt_review(zpath, original, replacement):
    require(sha(zpath)=='64d152dc3c9d97dcc7f837aa9ce431b1fb72c74b2ca6ab1a6409c87f62cf3972', 'Unexpected original QtCore review archive')
    with zipfile.ZipFile(zpath) as z:
        require(len(z.namelist())==len(set(z.namelist())) and z.testzip() is None,'Invalid QtCore evidence ZIP')
        for n in z.namelist(): safe(n)
        def text(n): return z.read(n).decode('utf-8',errors='replace')
        r=json.loads(text('logs/result.json'))
        require(type(r['gui_exit']) is int and r['gui_exit']==0,'QtCore GUI exit not successful')
        for k in ('constructor_marker','modified_copy_dyld_path','original_unchanged','manual_gui_confirmation'):
            require(r.get(k) is True,'QtCore evidence missing '+k)
        require(r['original_qtcore_sha256']==sha(original/QTCORE),'QtCore evidence belongs to another original')
        require(r['replacement_qtcore_sha256']!=r['original_qtcore_sha256'],'Unchanged QtCore')
        expected=dict((n,h) for h,n in (line.split() for line in (ROOT/'licensing_templates/historical-source-sha256.txt').read_text().splitlines()))
        commands=json.loads(text('logs/commands.json'))
        require(commands['source_sha256']==expected['qt-everywhere-src-6.12.0.tar.xz'],'Unexpected Qt source')
        require('PV_LGPL_REPLACEMENT_TEST' in text('logs/qtcore-marker.diff'),'Source modification absent')
        require('PV_LGPL_REPLACEMENT_TEST' in text('logs/gui.log'),'Runtime marker absent')
        require(any('dyld' in l.lower() and 'PumpViewer-replacement.app' in l and 'QtCore.framework' in l for l in text('logs/gui.log').splitlines()),'dyld path missing')
        require(text('replacement/original-id.txt')==text('replacement/replacement-id.txt'),'Install ID mismatch')
        before=[l.split()[0] for l in text('replacement/before.sha256').splitlines()]
        require(len(before)==2 and before[0]==r['original_qtcore_sha256'] and before[1]==sha(replacement),'Replacement binary not the tested input')
        require(text('replacement/after.sha256').split()[0]==r['replacement_qtcore_sha256'],'Replacement post-sign hash mismatch')
        require(text('replacement/version.txt').strip()=='pump-viewer 0.10.0 beta','Unexpected original candidate version')
        for n in ('logs/configure.log','logs/build.log','logs/replacement.log','replacement/codesign-verify.txt'):
            require(bool(text(n).strip()),'Missing QtCore build/signing log '+n)
    return {'archive_sha256':sha(zpath),'result':r,'source_sha256':commands['source_sha256'],'replacement_input_sha256':sha(replacement)}


def confirm(prompt, phrase):
    require(input(prompt+'\nType '+phrase+' only if verified: ').strip()==phrase,'Confirmation withheld; no approval created')


def final_replacement(app,replacement,project,out):
    env=dict(os.environ,PV_LGPL_EXPECT_VERSION=APP_VERSION,PV_LGPL_TEST_MARKER='1',DYLD_PRINT_LIBRARIES='1',QT_QPA_PLATFORM='cocoa')
    before=object_sha(fingerprint(app)); lab=out/'final-replacement'
    with (out/'replacement.log').open('wb') as log:
        subprocess.run(['/bin/bash',str(ROOT/'build/lgpl_replacement_test.sh'),str(app),str(replacement),str(lab)],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    copy=lab/'PumpViewer-replacement.app'; signature(copy); candidate_version(copy)
    print('Replacement GUI: check external-project Head, Drawdown, 3D and PNG export outside project; close normally.',flush=True)
    with (out/'replacement-gui.log').open('wb') as log:
        result=subprocess.run([str(copy/EXE),'--pmwin',str(project)],env=env,stdout=log,stderr=subprocess.STDOUT).returncode
    text=(out/'replacement-gui.log').read_text(errors='replace')
    require(result==0 and 'PV_LGPL_REPLACEMENT_TEST' in text,'Final replacement did not run marker/GUI successfully')
    require(any('dyld' in l.lower() and str(copy) in l and 'QtCore.framework' in l for l in text.splitlines()),'Final replacement dyld path not observed')
    require(sha(copy/QTCORE)!=sha(app/QTCORE),'Replacement unchanged')
    require(object_sha(fingerprint(app))==before,'Original final candidate changed')
    confirm('Did the modified 1.0.0 GUI actually pass all four checks?', 'YES')
    return {'gui_exit':result,'constructor_marker':True,'modified_copy_dyld_path':True,'original_unchanged':True,
            'manual_gui_confirmation':True,'original_sha256':sha(app/QTCORE),'replacement_sha256':sha(copy/QTCORE),
            'gui_log_sha256':sha(out/'replacement-gui.log'),'helper_log_sha256':sha(out/'replacement.log')}


def technical(a):
    native_mac(); checkout=clean_commit()
    e=Evidence(a.evidence); old=a.original.resolve(); app=a.candidate.resolve(); stage=a.stage.resolve()
    commit=candidate_source_commit(app,checkout)
    require(a.project.is_dir(),'external-project folder missing')
    checksums(stage,a.stage_sums)
    previous=read_json(stage/'review.json'); inv=read_json(stage/'THIRD_PARTY_INVENTORY.json')
    require(previous['status']=='REVIEW_PENDING' and not previous.get('files_sha256'),'Expected unfrozen reconciled stage')
    for k in ('owner_adhoc_distribution_approved','source_correspondence_and_access_verified'): require(previous.get(k) is True,'Required prior flag absent: '+k)
    require(inv['candidate_evidence_sha256']==EXPECTED and not inv['unmatched_toc_entries'],'Wrong/unreconciled inventory')
    require(len(inv['native_files'])==585 and len(inv['reconciled_toc'])==811 and all(r['owner'] for r in inv['native_files']+inv['reconciled_toc']),'Incomplete component ownership')
    # Recheck source chain against exact evidence and local downloaded assets.
    with checked_zip(a.extra,EXTRA) as extra, checked_zip(a.source_review,SOURCE) as src, checked_zip(a.wheel_review,WHEEL) as wheel:
        require(extra.read('summary.json') and json.loads(extra.read('summary.json'))['evidence_sha256']==EXPECTED,'Wrong extra evidence')
        chain=source_chain(e,src,wheel,a.sources)
        # Reconstruct the original unmatched TOC inventory from the audited evidence.
        from lic02_rel10a import generate
        with tempfile.TemporaryDirectory(prefix='pv-original-inventory-') as tmp:
            generate(e,Path(tmp)); baseline=read_json(Path(tmp)/'stage/THIRD_PARTY_INVENTORY.json')
            native,toc,claims,_=classify(e,extra,baseline)
            reproduced=Path(tmp)/'stage'
            groups,unresolved=copy_source_notices(reproduced,src,a.sources)
            core=pyobjc_notice(reproduced,a.pyobjc_source,False)
            conda=conda_notices(reproduced,extra,claims)
            mapped=baseline['candidate_component_mapping']; by_name={r['name']:r for r in mapped}
            by_name['pyobjc-core']['notice_files']+=core
            for name in ('PySide6_Essentials','shiboken6'):
                by_name[name]['notice_files']+=groups['qt/PySide-Shiboken-6.12.0']
            by_name['PySide6_Essentials']['notice_files']+=groups['qt/Qt-6.12.0']
            by_name['PySide6_Essentials']['shipped_paths_or_PYZ_modules'].append({'kind':'PYZ','destination':'PySide6','type':'PYMODULE'})
            by_name['vtk']['notice_files']+=groups['native/VTK-9.7.2']
            pillow=next(n for n in wheel.namelist() if n.startswith('notices/020-pillow/') and n.endswith('/LICENSE'))
            by_name['pillow']['notice_files'].append(put(reproduced,'LICENSES/native/Pillow-13.0.0-wheel-LICENSE',wheel.read(pillow)))
            for row in mapped:
                row['notice_files']=sorted(set(row['notice_files'])); row['review_state']='NOTICE_MAPPING_RECONCILED_PENDING_FINAL_REVIEW'
            put(reproduced,'LICENSES/source-access/verified-upstream-chain.json',(json.dumps(chain,indent=2)+'\n').encode())
            put(reproduced,'LICENSES/source-access/historical-source-manifest.json',src.read('historical/THIRD_PARTY_SOURCE_MANIFEST.json'))
            put(reproduced,'LICENSES/source-access/build-record-gaps.md',src.read('build-materials/BUILD_RECORD_GAPS.md'))
            def notice_hashes(root):
                return {p.relative_to(root).as_posix():sha(p) for p in (root/'LICENSES').rglob('*') if p.is_file()}
            reproduced_hashes=notice_hashes(reproduced)
            require(reproduced_hashes==notice_hashes(stage),'Original notice payload differs from independent regeneration')
            require(mapped+conda==inv['candidate_component_mapping'],'Component-to-notice mapping differs from regenerated mapping')
            require(unresolved==inv.get('attribution_reference_review',[]),'Attribution review differs from regenerated evidence')
        require(native==inv['native_files'] and toc==inv['reconciled_toc'],'Reconciled ownership changed')
    require(not inv.get('path_or_link_policy_hits') and inv.get('application_font_notice_matched') is True,'Policy or font review failed')
    for r in inv.get('attribution_reference_review',[]):
        require(r.get('disposition','').startswith('Wayland-only metadata;') and r.get('reference','').endswith('/wayland/protocols/appmenu/LGPL-2.1-or-later.txt'),'Unresolved attribution: '+str(r))
    rows=inv['candidate_component_mapping']; files=lic02.payload_files(stage)
    require(len(rows)>=45,'Incomplete package mapping')
    for r in rows:
        require(all(r.get(k) for k in ('name','version','origin','license_expression','shipped_paths_or_PYZ_modules','notice_files','review_evidence')),'Incomplete package row')
        require(all(n.startswith('LICENSES/') and n in files for n in r['notice_files']),'Missing original notice: '+r['name'])
    for group in ('qt','native','fonts','python','source-access'):
        require(any(p.startswith('LICENSES/'+group+'/') for p in files),'Missing notice group '+group)
    out=newdir(a.out)
    compare=compare_bundle(old,app,e); dump(out/'candidate-comparison.json',compare)
    qt=check_qt_review(a.qtcore_review,old,a.replacement); dump(out/'original-qtcore-check.json',qt)
    finalqt=final_replacement(app,a.replacement.resolve(),a.project.resolve(),out); dump(out/'final-qtcore-check.json',finalqt)
    require(clean_commit()==checkout and candidate_source_commit(app,checkout)==commit,'Source or candidate changed during review')
    # Coverage of embedded third-party code and rights cannot be inferred merely
    # from file counts. Record accountable, explicit technical review findings.
    dump(out/'notice-review-index.json',{'components':rows,'attribution_exceptions':inv.get('attribution_reference_review',[]),'notice_payload_sha256':files})
    print('Review the actual stage: '+str(stage)+'\nIndex: '+str(out/'notice-review-index.json'),flush=True)
    reviewer=input('Technical reviewer name (not owner approval): ').strip(); require(bool(reviewer),'Reviewer required')
    findings={}
    for key, prompt, phrase in (
        ('notice_mapping_reviewed','Review every inventory row, original notice text, attributions and the Wayland-only exception. Are all shipped components mapped with applicable notices?','NOTICES REVIEWED'),
        ('native_and_embedded_components_reviewed','Review embedded Qt/PySide, VTK/Viskores, Pillow codecs (FTL, IJG, Eigen, GL2PS etc. as applicable), Miniforge, PyInstaller and font licences. No unresolved component or source obligation may remain.','EMBEDDED REVIEWED'),
        ('lgpl_rights_preserved','Review LGPL_SOURCE_ACCESS.md and LGPL_REPLACEMENT_GUIDE.md, original and final replacement evidence, and corresponding-source limitations. Are user modification, relinking and debugging rights preserved?','RIGHTS REVIEWED')):
        confirm(prompt,phrase)
        finding=input('Record concrete evidence reviewed and resolution of gaps (nonempty): ').strip()
        require(len(finding)>=20,'Specific review finding required'); findings[key]=finding
    findings['modified_library_test_ready']='Source-modified QtCore archive checked and successful replacement repeated on exact 1.0.0 candidate.'
    require(clean_commit()==checkout and candidate_source_commit(app,checkout)==commit,'Source or candidate changed during reviewer prompts')
    checksums(stage,a.stage_sums)
    # Preserve all upstream texts; do not mutate old stage or any frozen app.
    dst=out/'stage'; shutil.copytree(stage,dst)
    shutil.copyfile(ROOT/'build/lgpl_replacement_test.sh',dst/'lgpl_replacement_test.sh')
    for name in ('THIRD_PARTY_LICENSES.md','LIC02_VERIFICATION.md','LGPL_REPLACEMENT_GUIDE.md','LGPL_SOURCE_ACCESS.md'):
        p=dst/name; text=p.read_text(encoding='utf-8')
        if name=='THIRD_PARTY_LICENSES.md':
            text=text.replace('Pump Viewer 0.10.0 beta','Pump Viewer 1.0.0').replace('The application is a local validation candidate; redistribution is not authorized by this document.','Distribution requires exact-candidate verification and owner authorization; this document alone is not authorization.')
        elif name=='LIC02_VERIFICATION.md':
            text=('''# LIC-02 engineering evidence — 1.0.0\n\nThe original REL-1.0-A third-party inventory is retained. The final candidate has been compared with that bundle and the source-modified QtCore replacement was repeated. See LICENSES/review/final-technical-review.json. Owner approval and exact application source publication are separate requirements. No vendor build attestation is inferred.\n''')
        elif name=='LGPL_REPLACEMENT_GUIDE.md':
            text+='\nFor the 1.0.0 bundle set PV_LGPL_EXPECT_VERSION=1.0.0 when running the replacement script.\n'
        p.write_text(text,encoding='utf-8')
    final_record={'version':APP_VERSION,'source_commit':commit,'review_tool_commit':checkout,'candidate_comparison':compare,'original_qtcore':qt,'final_qtcore':finalqt,
                  'reviewer':reviewer,'date':now(),'technical_findings':findings,'source_chain':chain,
                  'prior_stage_checksums_sha256':sha(a.stage_sums),'regenerated_notice_count':len(reproduced_hashes),'regenerated_notice_hashes_sha256':object_sha(reproduced_hashes),'application_source_publication_required_before_distribution':True}
    # The source chain log contains only third-party verification; no private paths
    # from GUI logs or evidence archives are copied into distributable docs.
    reviewdir=dst/'LICENSES/review'; reviewdir.mkdir(parents=True,exist_ok=False)
    dump(reviewdir/'final-technical-review.json',final_record)
    for row in rows: row['review_state']='REVIEWED'; row['review_evidence']+='; final technical review: LICENSES/review/final-technical-review.json'
    inv.update(review_status='REVIEWED_PREBUILD',final_component_mapping=rows,stage9k_pending=[],final_candidate_comparison=compare,final_source_commit=commit)
    inv.pop('candidate_component_mapping',None)
    dump(dst/'THIRD_PARTY_INVENTORY.json',inv)
    review={'status':'REVIEW_PENDING','reviewer':reviewer,'date':now(),'evidence':'LICENSES/review/final-technical-review.json',
            **dict.fromkeys(FLAGS,True),'owner_licence_approved':False,'files_sha256':{},
            'final_candidate_fingerprint_sha256':compare['candidate_fingerprint_sha256'],'final_source_commit':commit,'review_tool_commit':checkout,
            'technical_review_payload_sha256':lic02.payload_files(dst)}
    pending_payload_check(dst,review)
    dump(dst/'review.json',review)
    print('Technical review complete: 6/7; awaiting Daria. Stage:',dst)


def pending_payload_check(stage, review):
    """Check every owner-independent gate prerequisite before asking Daria."""
    files = lic02.payload_files(stage)
    require(review.get('technical_review_payload_sha256') == files, 'Technical review payload changed')
    require((stage/'LICENSE').read_bytes() == lic02.PRODUCT_LICENSE.read_bytes(), 'Product licence differs')
    for name in lic02.DOCS:
        require(name in files and 'REVIEW_PENDING' not in (stage/name).read_text(encoding='utf-8'),
                'Missing or pending LIC-02 document: '+name)
    inv = read_json(stage/'THIRD_PARTY_INVENTORY.json')
    require(inv.get('review_status') == 'REVIEWED_PREBUILD' and not inv.get('stage9k_pending') and
            bool(inv.get('final_component_mapping')), 'Component mapping incomplete')
    for row in inv['final_component_mapping']:
        require(row.get('review_state') == 'REVIEWED' and all(row.get(k) for k in
                ('name','version','origin','license_expression','shipped_paths_or_PYZ_modules','notice_files','review_evidence')),
                'Incomplete reviewed component row')
        require(isinstance(row['notice_files'],list) and all(n.startswith('LICENSES/') and n in files for n in row['notice_files']),
                'Component notice missing: '+row['name'])
    for name in ('GPL-3','LGPL-3','MPL-2.0'):
        require('LICENSES/common/'+name in files, 'Missing common licence: '+name)
    for group in ('qt','native','fonts','python','source-access'):
        require(any(k.startswith('LICENSES/'+group+'/') for k in files), 'Missing licence group: '+group)
    record = read_json(stage/'LICENSES/review/final-technical-review.json')
    require(record['source_commit'] == review['final_source_commit'] and
            record['review_tool_commit'] == review['review_tool_commit'] and
            record['candidate_comparison']['candidate_fingerprint_sha256'] == review['final_candidate_fingerprint_sha256'] and
            record['reviewer'] == review['reviewer'] and all(record['technical_findings'].get(k) for k in TECH),
            'Technical record does not bind the reviewed candidate, source and findings')
    for key in ('original_qtcore','final_qtcore'):
        qt = record[key]['result'] if key == 'original_qtcore' else record[key]
        require(type(qt['gui_exit']) is int and qt['gui_exit'] == 0 and all(qt.get(k) is True for k in
                ('constructor_marker','modified_copy_dyld_path','original_unchanged','manual_gui_confirmation')),
                'Incomplete replacement evidence: '+key)


def owner_statement_text(review):
    return (OWNER_TEXT + '\nSource commit: ' + review['final_source_commit'] +
            '\nCandidate fingerprint SHA-256: ' + review['final_candidate_fingerprint_sha256'] +
            '\nTechnical review payload SHA-256: ' + object_sha(review['technical_review_payload_sha256']))


def owner_statement(a):
    stage=a.stage.resolve(); r=read_json(stage/'review.json')
    require(r['status']=='REVIEW_PENDING' and not r['owner_licence_approved'] and all(r.get(k) is True for k in FLAGS if k!='owner_licence_approved'),'Technical review not complete')
    pending_payload_check(stage,r)
    print(owner_statement_text(r))


def approve(a):
    native_mac(); stage=a.stage.resolve(); r=read_json(stage/'review.json')
    require(r['status']=='REVIEW_PENDING' and not r['owner_licence_approved'] and all(r.get(k) is True for k in FLAGS if k!='owner_licence_approved'),'Technical review not complete')
    pending_payload_check(stage,r)
    require(r['review_tool_commit']==clean_commit(),'Review checkout commit changed')
    expected=owner_statement_text(r)
    print(expected,flush=True)
    require(a.owner_statement.read_text(encoding='utf-8').strip()==expected,'Exact explicit owner statement required; do not create on her behalf')
    r['owner_licence_approved']=True; r['owner_approval']={'statement':expected,'statement_sha256':sha(a.owner_statement),'recorded_utc':now(),'authentication':'Owner-supplied statement; not a cryptographic identity attestation'}
    r['status']='APPROVED_FOR_RC_BUILD'
    # Check before writing a frozen stage. The original gate is not bypassed.
    old=(stage/'review.json').read_bytes()
    try:
        dump(stage/'review.json',r); lic02.freeze(stage); lic02.check_review(stage)
    except Exception:
        (stage/'review.json').write_bytes(old); raise
    print('LIC-02 gate PASS: 7/7; frozen stage. No upload performed.')


def package(a):
    native_mac(); stage=a.stage.resolve(); app=a.candidate.resolve(); checkout=clean_commit()
    commit=candidate_source_commit(app,checkout)
    review=lic02.check_review(stage)
    pending_payload_check(stage,review)
    require(review['review_tool_commit']==checkout,'Review checkout commit changed')
    require(review.get('owner_approval',{}).get('statement')==owner_statement_text(review),'Missing explicit 1.0.0 owner approval')
    require(review.get('final_source_commit')==commit,'Source commit differs from approved candidate')
    before=object_sha(fingerprint(app)); require(before==review.get('final_candidate_fingerprint_sha256'),'Candidate differs from reviewed binary')
    require(review.get('technical_review_payload_sha256')==lic02.payload_files(stage),'Payload differs from technical review')
    signature(app); candidate_version(app); audit(app)
    out=newdir(a.out); image=out/'image-root';image.mkdir(); copy=image/'PumpViewer.app'
    run('/usr/bin/ditto',app,copy); require(object_sha(fingerprint(copy))==before,'Staged copy differs')
    res=copy/RES; record=lic02.stage_bundle(stage,res)
    manifest={'product':'Pump Viewer','version':APP_VERSION,'release_channel':'stable','display_version':APP_VERSION,'source_commit':commit,
              'review_tool_commit':checkout,'packages':read_json(app.parent.parent/'candidate.json')['packages'],
              'candidate_fingerprint_sha256':before,'architecture':'arm64','minimum_macos':'26.0','signing':'ad-hoc','notarization':'none',
              'lic02':record,'ffmpeg_bundled':False,'created_utc':now(),
              'distribution_note':'Owner-approved candidate; publish exact application source and satisfy documented source-access obligations before binary distribution.'}
    dump(res/'build-manifest.json',manifest)
    (image/'READ ME.txt').write_text('Pump Viewer 1.0.0 — macOS arm64 (macOS 26+).\nAd-hoc signed, not notarized. Verify the release SHA-256.\nThird-party licences and LGPL source/replacement instructions: PumpViewer.app/Contents/Resources/PumpViewerLicensing.\nApplication source: https://github.com/dayermakova/pump-viewer\n',encoding='utf-8')
    run('/usr/bin/codesign','--force','--sign','-','--timestamp=none',copy); signature(copy,out/'codesign.log'); lic02.verify_bundle(copy,stage); candidate_version(copy)
    # All additions must be exactly the reviewed licence resources and manifest.
    # Outer signing may change the executable's signature and seal metadata only.
    original_payload={k:v for k,v in fingerprint(app).items() if comparable_path(k)}
    sealed_payload={k:v for k,v in fingerprint(copy).items() if comparable_path(k) and not k.startswith((RES/'PumpViewerLicensing').as_posix()+'/')}
    require(original_payload==sealed_payload,'Packaging changed unreviewed code/data or links')
    require((app/EXE).stat().st_mode == (copy/EXE).stat().st_mode, 'Sealing changed executable permissions')
    compare_executable_seal(app/EXE,copy/EXE)
    require((app/'Contents/Info.plist').read_bytes()==(copy/'Contents/Info.plist').read_bytes(),'Sealing changed Info.plist')
    # Licence texts may mention excluded components; exact stage hashes cover them.
    audit(app)
    dmg=out/'PumpViewer-1.0.0-macos-arm64.dmg'
    unverified=out/'PumpViewer-1.0.0-macos-arm64.unverified.dmg'
    run('/usr/bin/hdiutil','create','-volname','Pump Viewer 1.0.0','-srcfolder',image,'-format','UDZO',unverified,log=out/'dmg-create.log')
    run('/usr/bin/hdiutil','verify',unverified,log=out/'dmg-verify.log')
    mount=out/'mount';mount.mkdir()
    run('/usr/bin/hdiutil','attach','-nobrowse','-readonly','-mountpoint',mount,unverified,log=out/'attach.log')
    try:
        mounted=mount/'PumpViewer.app'; signature(mounted,out/'mounted-codesign.log'); lic02.verify_bundle(mounted,stage)
        require(fingerprint(mounted)==fingerprint(copy),'Mounted app differs from sealed app')
    finally: run('/usr/bin/hdiutil','detach',mount,log=out/'detach.log')
    require(object_sha(fingerprint(app))==before,'Original candidate changed')
    require(clean_commit()==checkout and lic02.check_review(stage)==review,'Review/source changed during packaging')
    unverified.rename(dmg)
    manifest.update(artifact={'name':dmg.name,'size_bytes':dmg.stat().st_size,'sha256':sha(dmg)},dmg_verification='PASS',
                    internal_manifest_sha256=sha(res/'build-manifest.json'),source_publication_verified=False)
    dump(out/'build-manifest.json',manifest)
    (out/'SHA256SUMS.txt').write_text(f'{sha(dmg)}  {dmg.name}\n{sha(out/"build-manifest.json")}  build-manifest.json\n',encoding='ascii')
    print('APP=',copy,'\nDMG=',dmg,'\nBuilt source commit:',commit,'\nReview tool commit:',checkout,'\nPublish exact source and review workflow before any binary upload. Nothing uploaded.')


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    def command(name,func,args):
        x=sub.add_parser(name); x.set_defaults(func=func)
        for k in args: x.add_argument('--'+k,required=True,type=Path)
    command('build',build,['out'])
    command('technical-review',technical,['evidence','extra','source-review','wheel-review','sources','pyobjc-source','stage','stage-sums','original','candidate','qtcore-review','replacement','project','out'])
    command('owner-statement',owner_statement,['stage'])
    command('owner-approve',approve,['stage','owner-statement'])
    command('package',package,['stage','candidate','out'])
    a=p.parse_args(); a.func(a)

if __name__=='__main__': main()
