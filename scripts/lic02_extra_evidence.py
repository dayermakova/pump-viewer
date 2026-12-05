#!/usr/bin/env python3
"""Offline collection of missing provenance, including Mach-O UUIDs and conda records.
Run using the build venv. No changes to the source, app or installed environment.
Private evidence: review archive before sharing. Not a clearance tool.
"""
from __future__ import annotations
import argparse, ast, base64, collections, hashlib, importlib.metadata as md, json, os, re, subprocess, sys, tempfile, zipfile
from pathlib import Path
from lic02_rel10a import Evidence, sha, dump, safe, verify_app, EXPECTED

def command(args):
    p=subprocess.run([str(x) for x in args],capture_output=True,text=True,errors='replace')
    return {'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--evidence',required=True,type=Path); p.add_argument('--app',required=True,type=Path); p.add_argument('--source',required=True,type=Path); p.add_argument('--git',type=Path); p.add_argument('--output',required=True,type=Path); a=p.parse_args()
    e=Evidence(a.evidence); verify_app(e,a.app)
    if a.output.exists() or any(a.output.resolve().is_relative_to(x.resolve()) for x in (a.app,a.source,Path(sys.prefix),Path(sys.base_prefix))): raise ValueError('Use a new output path outside all source, app and environment directories')
    with tempfile.TemporaryDirectory(prefix='pv-lic02-extra-') as tmp:
        out=Path(tmp); base=Path(sys.base_prefix).resolve(); conda=base/'conda-meta'; cdir=out/'conda'; cdir.mkdir(); records={}; fileowners=collections.defaultdict(list)
        for path in sorted(conda.glob('*.json')):
            record=json.loads(path.read_text()); records[path.stem]=record
            for name in record.get('files',[]): fileowners[name].append(path.stem)
        sources={}; owners=collections.defaultdict(list)
        for d in md.distributions():
            for f in d.files or ():
                path=Path(d.locate_file(f)); owners[os.path.normpath(str(path))].append((d.metadata.get('Name'),d.version,f.hash))
        toc=e.toc('COLLECT')[0]+e.toc('PYZ')[1]; source_checks=[]; conda_used=set(); missing=[]
        for dest,src,typ in toc:
            if not isinstance(src,str): continue
            path=Path(src); norm=os.path.normpath(src)
            if not path.is_file():
                missing.append({'destination':dest,'source':src}); continue
            if norm not in sources: sources[norm]=sha(path)
            digest=sources[norm]; claims=[]
            for name,version,h in owners.get(norm,[]):
                expected=h.value if h and h.mode=='sha256' else None
                claims.append({'name':name,'version':version,'record_sha256_b64':expected,'matches':(base64.urlsafe_b64encode(bytes.fromhex(digest)).decode().rstrip('=')==expected) if expected else None})
            try: rel=Path(norm).relative_to(base).as_posix()
            except ValueError:
                try: rel=path.resolve().relative_to(base).as_posix()
                except ValueError: rel=None
            conda_claims=fileowners.get(rel,[]); conda_used.update(conda_claims)
            source_uuid=None
            if typ in ('EXTENSION','BINARY'):
                source_uuid=re.findall(r'^\s*uuid\s+(\S+)',command(['/usr/bin/otool','-l',path])['stdout'],re.M)
            source_checks.append({'source_uuid':source_uuid,'destination':dest,'type':typ,'source':src,'sha256':digest,'record_claims':claims,'conda_claims':conda_claims})
        dump(out/'source-file-checks.json',source_checks); dump(out/'missing-source-files.json',missing)
        for key in sorted(conda_used):
            r=records[key]; d=cdir/key; d.mkdir(); dump(d/'record.json',r)
            # Conda package cache's original license texts and recipe (if still present).
            candidates=[base/'pkgs'/key,base.parent/'pkgs'/key]
            link=r.get('link') or {}; source=link.get('source')
            if source: candidates.append(Path(source))
            for i,cache in enumerate(dict.fromkeys(candidates)):
                for sub in ('info/licenses','info/recipe','info/about.json','info/index.json','info/paths.json'):
                    root=cache/sub
                    files=[root] if root.is_file() else list(root.rglob('*')) if root.is_dir() else []
                    for f in files:
                        if not f.is_file() or f.is_symlink() or f.stat().st_size>8*1024*1024: continue
                        dest=d/f'cache-{i}'/f.relative_to(cache); dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(f.read_bytes())
        native=[]
        # Avoid case-folding collision of old otool-L and otool-l names.
        for r in e.obj('bundle/native-index.json'):
            path=a.app/r['path']; deps=command(['/usr/bin/otool','-L',path]); load=command(['/usr/bin/otool','-l',path]); native.append({'path':r['path'],'sha256':r['sha256'],'dependencies':deps,'load_commands':load})
        dump(out/'native-load-evidence.json',native)
        source_meta={'reported_commit':'eeb3c017352e9edb5987e75701cf574318ef08e5','git_verified':False}
        if a.git:
            head=command(['git','-C',a.git,'rev-parse','HEAD']); source_meta['head']=head
            tree=command(['git','-C',a.git,'ls-tree','-r','--name-only',source_meta['reported_commit']]); diffs=[]
            if tree['returncode']==0:
                for rel in tree['stdout'].splitlines():
                    try: safe(rel)
                    except ValueError: diffs.append(rel); continue
                    f=a.source/rel
                    q=subprocess.run(['git','-C',str(a.git),'show',source_meta['reported_commit']+':'+rel],capture_output=True)
                    if q.returncode or not f.is_file() or hashlib.sha256(q.stdout).hexdigest()!=sha(f): diffs.append(rel)
                snapshot_diffs=[]
                snapshot_names=e.names('source/')
                for name in snapshot_names:
                    rel=name.removeprefix('source/')
                    if rel.endswith(('.stdout.txt','.stderr.txt')): continue
                    q=subprocess.run(['git','-C',str(a.git),'show',source_meta['reported_commit']+':'+rel],capture_output=True)
                    if q.returncode or q.stdout!=e.read(name): snapshot_diffs.append(rel)
                source_meta.update({'tracked_files_compared':len(tree['stdout'].splitlines()),'current_checkout_differences_including_notice_patch':diffs,'evidence_source_snapshot_differences':snapshot_diffs,'git_verified':not diffs,'selected_evidence_files_match_git':not snapshot_diffs})
        dump(out/'source-checkout.json',source_meta)
        dump(out/'summary.json',{'evidence_sha256':EXPECTED,'conda_prefix':str(base),'conda_records_found':len(records),'conda_records_used':len(conda_used),'sources_checked':len(source_checks),'missing_sources':len(missing),'native_files':len(native),'note':'Installed file checks and UUIDs do not establish original wheel identity or corresponding source.'})
        # Preserve evidence checksums separately from the binary artifact manifest.
        (out/'SHA256SUMS.txt').write_text(''.join(f'{sha(f)}  {f.relative_to(out).as_posix()}\n' for f in sorted(out.rglob('*')) if f.is_file()),encoding='ascii')
        with zipfile.ZipFile(a.output,'x',zipfile.ZIP_DEFLATED) as z:
            for f in sorted(out.rglob('*')):
                if f.is_file(): z.write(f,f.relative_to(out))
    print(a.output,sha(a.output))
if __name__=='__main__': main()
