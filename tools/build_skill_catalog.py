"""Compile local data once; the combat planner reads only this cached artifact."""
import argparse,json,hashlib
from pathlib import Path
from collections import Counter
from swmanager.skill_catalog import compile_catalog

def build(root):
    root=Path(root);current=json.loads((root/'current.json').read_text(encoding='utf8'))
    snapshot=root/'snapshots'/current['snapshot'];catalog=compile_catalog(snapshot)
    raw=json.dumps(catalog,ensure_ascii=False,separators=(',',':')).encode();temp=root/'catalog.json.tmp';temp.write_bytes(raw);temp.replace(root/'catalog.json')
    manifest={'snapshot':current['snapshot'],'fetched_at':current['fetched_at'],'catalog_sha256':hashlib.sha256(raw).hexdigest(),
        'overrides_sha256':hashlib.sha256(Path('swmanager/skill_overrides.json').read_bytes()).hexdigest(),
        'monsters':len(catalog['monsters']),'skills':len(catalog['skills']),
        'targets':dict(Counter(s['target'] for s in catalog['skills'].values())),
        'review_skills':sum(bool(s['review']) for s in catalog['skills'].values())}
    (root/'catalog.manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    lines=['# 몬스터별 로컬 전투 정책','',f"데이터: {current['fetched_at']} / SWARFARM 공개 API",'',
        '공통: 실제 스킬 사용 가능 여부·대상 마스크를 우선. 공격은 속성 유리한 적, 도발은 실제 공격 가능한 적. 긴급 회복·해제·보호는 유효할 때 우선. 패시브는 클릭하지 않음.',
        '효과 기반 휴리스틱이며 실전 검증 완료를 뜻하지 않음. review가 있는 항목은 개별 검토 대상.', '']
    for m in sorted(catalog['monsters'].values(),key=lambda m:(m['name'],m['element'],m['com2us_id'])):
        lines.extend([f"## {m['name']} ({m['element']}) · {m['com2us_id']}",''])
        for sid in m['skill_ids']:
            s=catalog['skills'][str(sid)]
            lines.append(f"- {s['slot']}번 {s['name']}: "+('패시브 · 입력 제외' if s['passive'] else f"대상={s['target']} · "+' / '.join(s['rules'] or ['해석 검증 필요'])))
            if s['review']:lines.append('  검토: '+', '.join(s['review']))
        lines.append('')
    (root/'monster-plans.md').write_text('\n'.join(lines),encoding='utf8')
    print(json.dumps(manifest,ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',default='data-reference/swarfarm');build(p.parse_args().root)
