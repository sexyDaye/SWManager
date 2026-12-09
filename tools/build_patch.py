"""Build a cumulative local patch only after the retained full QA succeeds."""
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]

def build(version,previous,qa_path=None):
    if not all(re.fullmatch(r'\d+\.\d+\.\d+',v) for v in (version,previous)):
        raise ValueError('Explicit numeric versions required')
    qa=ROOT/qa_path if qa_path else ROOT/'qa-native'/f'map-recovery-{version}'
    result=json.loads((qa/'full-final/summary.json').read_text(encoding='utf8'))
    if not result['success'] or not result['complete'] or result['skipped']:
        raise ValueError('Full QA has not passed completely')
    releases=ROOT/'releases'
    before=json.loads((releases/f'PATCH-{previous}.json').read_text(encoding='utf8'))
    files=set(before['files'])
    files.update(p.relative_to(ROOT).as_posix() for directory in (qa,ROOT/'profiles/templates/arena',ROOT/'profiles/templates/exploration',ROOT/'profiles/templates/dungeon')
                 for p in directory.rglob('*') if p.is_file())
    files.update(('tests/test_arena_map_recovery.py','tests/test_exploration.py','swmanager/exploration.py',
                  'tools/register_exploration.py','tools/run_full_qa.py','tools/build_patch.py','탐색전투.md',
                  'tests/test_sale_home_recovery.py','tests/test_yellow_return.py',
                  'tests/test_arena_fast_home.py','tests/test_exploration_complete_home.py'))
    files.add('qa-native/arena-latency-20261019/home.png')
    files.update(('swmanager/battle_continue.py','tests/test_battle_continue.py','tests/test_arena_server_ending.py',
                  'tests/test_arena_wing_return.py','tests/test_siege_result.py','tests/test_arena_settlement.py',
                  'tests/test_idle_facility.py','qa-native/arena-server-ending-20261019/notice.png',
                  'qa-native/siege-result-20261019/result.png'))
    if any(p.startswith(('data-windows/','.venv/')) or p=='config.json' for p in files):
        raise ValueError('Private/runtime files cannot be packaged')
    hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in sorted(files)}
    manifest={'version':version,'files':hashes,'preserves':before['preserves'],
              'qa':f"{result['tests']} tests across {result['modules']} modules passed, no skips. Exploration is separate from the regular repeat-battle purchase policy. See Windows_전환_QA결과.md for actual runtime evidence and unverified live cases."}
    path=releases/f'PATCH-{version}.json'
    path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    archive=releases/f'WindowsMouseManager-{version}-patch.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for name in hashes:z.write(ROOT/name,name)
        z.write(path,path.name)
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:raise ValueError('CRC verification failed')
        for name,digest in hashes.items():
            if hashlib.sha256(z.read(name)).hexdigest()!=digest:raise ValueError(name)
    print(json.dumps({'version':version,'files':len(hashes),'bytes':archive.stat().st_size,'verified':True}))

if __name__=='__main__':build(*sys.argv[1:])
