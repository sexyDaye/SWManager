"""Package an explicit source/asset allowlist, excluding user credentials and DBs."""
import hashlib,json,sys,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    checks=json.loads((ROOT/'evidence/release-tests.json').read_text(encoding='utf8'))
    parity=json.loads((ROOT/'evidence/convenience-parity.json').read_text(encoding='utf8'))
    audit=json.loads((ROOT/'evidence/release-audit.json').read_text(encoding='utf8'))
    if not checks['success'] or not parity['success'] or audit['new_unresolved_findings']:raise ValueError('Release verification failed')
    files=set()
    def add_tree(name,extensions=None):
        for p in (ROOT/name).rglob('*'):
            if not p.is_file() or '__pycache__' in p.parts:continue
            if 'mumu-render-before' in p.parts:continue
            if extensions and p.suffix.lower() not in extensions:continue
            files.add(p)
    for name in ['rta_local','swmanager','profiles','data-reference/swarfarm',
                 'evidence/user-rosters-20261103','evidence/siege-20261103']:
        add_tree(name)
    for name in ['evidence/start-repair-20261103','evidence/rta-user-failures-20261103']:
        add_tree(name)
    add_tree('qa-native',{'.png','.jpg','.jpeg'})
    for p in ROOT.glob('*.bat'):files.add(p)
    for name in ['README.md','편의기능_검수.md','검증결과.md','requirements.txt','rta-config.json',
                 'manager-config.example.json','install-dependencies.ps1','connect_kakao.py',
                 'remote_setup.py','capture_recharge.py','tools/migrate_manager.py','tools/ngrok.exe',
                 'tools/build_local_release.py',
                 'evidence/release-tests.json','evidence/release-tests.log','evidence/convenience-parity.json',
                 'evidence/device-readonly-benchmark.json','evidence/photo-identity-replay.json',
                 'evidence/release-audit.json','evidence/preexisting-legacy-audit.json',
                 'evidence/user-authorized-settings.json','수정4_변경기록.md',
                 'evidence/final-parity-full/summary.json']:
        files.add(ROOT/name)
    entries=[]
    for p in sorted(files):
        rel=p.relative_to(ROOT).as_posix()
        if p.suffix in {'.sqlite3','.log-wal'} or rel=='manager-config.json' or 'data-runtime/' in rel:
            raise ValueError('Private runtime data in release: '+rel)
        entries.append({'path':rel,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    manifest={'version':'0.2.0','distribution':'source + assets; Python environment installed separately',
              'private_settings_included':False,'runtime_databases_included':False,'files':entries}
    (ROOT/'release-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    output=ROOT.parent/'SummonersRtaLocal-0.2.0-source.zip'
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
        for entry in entries:archive.write(ROOT/entry['path'],'SummonersRtaLocal-0.2.0/'+entry['path'])
        archive.write(ROOT/'release-manifest.json','SummonersRtaLocal-0.2.0/release-manifest.json')
    with zipfile.ZipFile(output) as archive:
        bad=archive.testzip()
        if bad:raise ValueError('Archive CRC failed: '+bad)
        names=archive.namelist()
        if any('/data-runtime/' in n or n.endswith('/manager-config.json') for n in names):raise ValueError('Private data leaked')
    result={'archive':str(output),'bytes':output.stat().st_size,'files':len(entries)+1,
            'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'crc_verified':True}
    (ROOT/'evidence/package.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
