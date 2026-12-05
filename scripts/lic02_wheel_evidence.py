#!/usr/bin/env python3
"""Compare archived build RECORDs, fresh/cached wheels and Mach-O UUIDs.
Download only when --download is explicitly supplied; never installs anything.
"""
from __future__ import annotations
import argparse, base64, collections, csv, hashlib, io, json, os, re, subprocess, sys, tempfile, urllib.parse, urllib.request, zipfile
from pathlib import Path
from lic02_rel10a import Evidence, owner_index, dump, sha, safe, EXPECTED

def canonical(n): return re.sub(r'[-_.]+','-',n).lower()
def hashes(data): return 'sha256='+base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')
def member_hash(z,n):
    with z.open(n) as f: h=hashlib.file_digest(f,'sha256').digest()
    return 'sha256='+base64.urlsafe_b64encode(h).decode().rstrip('=')
def records(text): return {r[0]:(r[1],r[2]) for r in csv.reader(io.StringIO(text)) if len(r)==3}
def uuid(path):
    p=subprocess.run(['/usr/bin/otool','-arch','arm64','-l',str(path)],capture_output=True,text=True)
    return re.findall(r'^\s*uuid\s+(\S+)',p.stdout,re.M) if p.returncode==0 else []
def normalize_rel(p): return '/'.join(part.replace('__dot__','.') for part in p.split('/'))
def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--evidence',type=Path,required=True); ap.add_argument('--wheel-dir',type=Path,required=True); ap.add_argument('--output',type=Path,required=True); ap.add_argument('--download',action='store_true'); ap.add_argument('--all',action='store_true'); a=ap.parse_args()
    e=Evidence(a.evidence); owners,meta=owner_index(e); mapping=collections.defaultdict(list)
    for kind,entries in [('COLLECT',e.toc('COLLECT')[0]),('PYZ',e.toc('PYZ')[1])]:
        for dest,src,typ in entries:
            if not isinstance(src,str): continue
            keys=owners.get(os.path.normpath(src),set())
            if len(keys)==1: mapping[next(iter(keys))].append((dest,src,typ,kind))
    wanted={'pyside6-essentials','shiboken6','vtk','pillow','pyobjc-core','pyobjc-framework-cocoa','certifi'}
    selected={k:meta[k] for k in sorted(mapping) if a.all or canonical(meta[k]['name']) in wanted}
    a.wheel_dir.mkdir(parents=True,exist_ok=True)
    if a.output.exists(): raise ValueError('Output exists')
    # Index actual signed candidate UUIDs by the normalized destination path.
    native={}
    for r in e.obj('bundle/native-index.json'):
        rel=normalize_rel(r['path']).removeprefix('Contents/Frameworks/')
        native[rel]=re.findall(r'^\s*uuid\s+(\S+)',e.text(r['evidence']+'/otool-L.stdout.txt'),re.M)
    with tempfile.TemporaryDirectory(prefix='pv-wheel-evidence-') as tmp:
        out=Path(tmp); logs=out/'downloads'; logs.mkdir(); result=[]
        for key,d in selected.items():
            name,version=d['name'],d['version']; print('Checking',name,version,flush=True)
            public_digests={}; index_error=None
            if a.download:
                try:
                    url='https://pypi.org/pypi/'+urllib.parse.quote(name,safe='')+'/'+urllib.parse.quote(version,safe='')+'/json'
                    with urllib.request.urlopen(url,timeout=30) as f: public=json.load(f)
                    public_digests={r['filename']:r['digests']['sha256'] for r in public.get('urls',[]) if r.get('digests',{}).get('sha256')}
                    dump(logs/(key+'-pypi-hashes.json'),public_digests)
                except Exception as exc: index_error=str(exc)
            if a.download:
                env=dict(os.environ,PIP_CONFIG_FILE=os.devnull,PIP_DISABLE_PIP_VERSION_CHECK='1')
                cmd=[sys.executable,'-m','pip','--isolated','--disable-pip-version-check','download','--no-cache-dir','--no-deps','--only-binary=:all:','--index-url','https://pypi.org/simple','--timeout','30','--retries','1','--dest',str(a.wheel_dir),f'{name}=={version}']
                q=subprocess.run(cmd,env=env,capture_output=True,text=True); (logs/(key+'.txt')).write_text(q.stdout+'\n'+q.stderr,encoding='utf-8'); download_rc=q.returncode
            else: download_rc=None
            candidates=[]
            for f in a.wheel_dir.glob('*.whl'):
                parts=f.name.split('-');
                if len(parts)>=5 and canonical(parts[0])==canonical(name) and parts[1]==version: candidates.append(f)
            folder=d['evidence']; oldtags=set(re.findall(r'^Tag: (.+)$',e.text(folder+'/WHEEL'),re.M))
            row={'name':name,'version':version,'download_returncode':download_rc,'installed_tags':sorted(oldtags),'pypi_metadata_error':index_error,'wheels':[]}
            old=records(e.text(folder+'/RECORD')); local_files={os.path.normpath(f['installed_path']):f['record_path'] for f in e.obj(folder+'/files.json')}
            for f in sorted(candidates):
                w={'filename':f.name,'sha256':sha(f),'checks':[],'notice_files':[]}; row['wheels'].append(w)
                w['pypi_expected_sha256']=public_digests.get(f.name)
                w['pypi_digest_matches']=(w['sha256']==w['pypi_expected_sha256']) if w['pypi_expected_sha256'] else None
                with zipfile.ZipFile(f) as z:
                    names=z.namelist(); records_names=[n for n in names if n.endswith('.dist-info/RECORD')]; tag_names=[n for n in names if n.endswith('.dist-info/WHEEL')]
                    if len(records_names)!=1 or len(tag_names)!=1: w['error']='Missing or ambiguous wheel metadata'; continue
                    tags=set(re.findall(r'^Tag: (.+)$',z.read(tag_names[0]).decode('utf-8'),re.M)); w['wheel_tags']=sorted(tags); w['same_tags']=tags==oldtags
                    r=records(z.read(records_names[0]).decode('utf-8'))
                    for dest,src,typ,kind in mapping[key]:
                        rel=local_files[os.path.normpath(src)]; rec=old.get(rel); rec_w=r.get(rel); c={'destination':dest,'kind':kind,'type':typ,'record_path':rel,'installed_record_equals_wheel_record':bool(rec and rec_w and rec[0] and rec[0]==rec_w[0] and rec[1]==rec_w[1])}
                        if rel in names and rec_w and rec_w[0].startswith('sha256='):
                            c['wheel_member_hash_verified']=member_hash(z,rel)==rec_w[0]
                            if typ in ('EXTENSION','BINARY') and dest in native:
                                t=out/'probe.macho'
                                with z.open(rel) as input,t.open('wb') as output:
                                    import shutil; shutil.copyfileobj(input,output)
                                c['wheel_arm64_uuid']=uuid(t); c['bundle_arm64_uuid']=native[dest]; c['uuid_matches']=bool(c['wheel_arm64_uuid'] and c['wheel_arm64_uuid']==native[dest]); t.unlink()
                        else: c['wheel_member_hash_verified']=False
                        w['checks'].append(c)
                    # Copy original notice files, not code. Keep only the review material.
                    for n in names:
                        if n.endswith('/') or '.dist-info/' not in n: continue
                        bn=Path(n).name
                        if not re.search(r'(?i)license|licence|copying|notice|copyright|authors',bn) or bn.endswith(('.py','.pyc','.so','.dylib')): continue
                        if z.getinfo(n).file_size>8*1024*1024: continue
                        dst=out/'notices'/key/f.name/safe(n); dst.parent.mkdir(parents=True,exist_ok=True); dst.write_bytes(z.read(n)); w['notice_files'].append(dst.relative_to(out).as_posix())
                checks=w['checks']; w['record_matches']=sum(c['installed_record_equals_wheel_record'] for c in checks); w['member_hash_matches']=sum(c['wheel_member_hash_verified'] for c in checks); w['native_uuid_matches']=sum(c.get('uuid_matches') is True for c in checks); w['native_uuid_checks']=sum('uuid_matches' in c for c in checks)
            result.append(row)
        dump(out/'wheel-comparisons.json',{'candidate_evidence_sha256':EXPECTED,'packages':result,'note':'Fresh wheel RECORD and arm64 UUID comparison supports provenance but does not prove original downloaded wheel or absence of downstream source patches. Review all mismatches and missing UUIDs.'})
        with zipfile.ZipFile(a.output,'x',zipfile.ZIP_DEFLATED) as z:
            for f in sorted(out.rglob('*')):
                if f.is_file(): z.write(f,f.relative_to(out))
    print(a.output,sha(a.output))
if __name__=='__main__': main()
