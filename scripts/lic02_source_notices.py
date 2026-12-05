#!/usr/bin/env python3
"""Extract candidate upstream notice/attribution evidence from verified source assets."""
import argparse, hashlib, json, re, tarfile, zipfile
from pathlib import Path, PurePosixPath
from lic02_rel10a import ROOT, sha, safe, dump, now

def wanted(name):
    p=PurePosixPath(name); b=p.name.lower()
    if b.endswith(('.c','.cpp','.h','.hpp','.py','.pyc','.js','.qml','.java','.rs','.cmake','.sh','.so','.dylib','.png','.pdf','.html')): return False
    return (re.search(r'(?i)(^|[_.-])(licen[cs]es?|copying|copyright|notice|authors|credits|third.party|attributions?)([_.-]|$)',p.name) is not None or any(x.lower()=='licenses' for x in p.parts[:-1]) or b in ('reuse.toml','qt_attribution.json','qt_attributions.json'))
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--sources',required=True,type=Path); p.add_argument('--output',required=True,type=Path); a=p.parse_args(); expected={}
    for line in (ROOT/'licensing_templates/historical-source-sha256.txt').read_text().splitlines():
        h,name=line.split(); f=a.sources/name
        if sha(f)!=h: raise ValueError('Source asset checksum mismatch: '+name)
        expected[name]=h
    if a.output.exists(): raise ValueError('Output exists')
    counts={}
    with zipfile.ZipFile(a.output,'x',zipfile.ZIP_DEFLATED) as out:
        for name in expected:
            f=a.sources/name; count=0
            if name.endswith(('.tar.gz','.tar.xz')):
                with tarfile.open(f,'r|*') as tar:
                    for member in tar:
                        if not member.isfile() or not 0<member.size<=8*1024*1024: continue
                        rel=str(safe(member.name))
                        if name.startswith('qt-everywhere') and not any(x in PurePosixPath(rel).parts for x in ('qtbase','qtdeclarative','qtsvg','LICENSES')) and not (len(PurePosixPath(rel).parts)<=2 and wanted(rel)): continue
                        if not wanted(rel): continue
                        stream=tar.extractfile(member)
                        if stream is None: continue
                        out.writestr('candidate-notices/'+name+'/'+rel,stream.read()); count+=1
            elif name.endswith('.zip'):
                with zipfile.ZipFile(f) as z:
                    for m in z.infolist():
                        if m.is_dir() or not 0<m.file_size<=8*1024*1024: continue
                        rel=str(safe(m.filename))
                        # Small published build material archive: retain all docs/metadata; no executable code is run.
                        if wanted(rel) or rel.lower().endswith(('.md','.txt','.json')):
                            out.writestr('build-materials/'+rel,z.read(m)); count+=1
            elif name.endswith('.json'): out.write(f,'historical/'+name); count=1
            counts[name]=count
        for receipt in ('source-verification.log','SOURCE_SHA256SUMS.txt','published-list.sha256'):
            if (a.sources/receipt).is_file(): out.write(a.sources/receipt,receipt)
        out.writestr('receipt.json',json.dumps({'utc':now(),'source_asset_sha256':expected,'files_extracted':counts,'note':'Verified archive bytes and candidate notices only. No correspondence or module coverage approval. Anonymous access is evidenced by the separate download log.'},indent=2)+'\n')
    print(a.output,sha(a.output))
if __name__=='__main__': main()
