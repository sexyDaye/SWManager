"""Read saved profiles/assets, write an offline audit; never touches game or DB."""
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'qa-native/world-arena-20261103'


def family_scores(image, identity, catalog):
    """Exhaust the elemental family instead of the lossy atlas shortlist."""
    result = []
    for key, monster in catalog['monsters'].items():
        if key[:-1] != identity[:-1]:
            continue
        path = ROOT / 'data-reference/swarfarm/icons/monsters' / monster['image_filename']
        if not path.exists():
            continue
        ref = cv2.cvtColor(np.asarray(Image.open(path).convert('RGB')), cv2.COLOR_RGB2BGR)
        ref = cv2.GaussianBlur(cv2.resize(ref, (100, 100)).astype(np.float32), (3, 3), 0)
        best = -1
        for inset in (4, 6):
            crop = image.crop((inset, inset, image.width-inset, image.height-inset)).resize((100, 100))
            scene = cv2.cvtColor(np.asarray(crop.convert('RGB')), cv2.COLOR_RGB2BGR).astype(np.float32)
            scene = cv2.GaussianBlur(scene, (3, 3), 0)
            for scale in (.95, 1, 1.05):
                patch = cv2.resize(ref[30:72, 40:88], None, fx=scale, fy=scale)
                best = max(best, float(cv2.matchTemplate(scene[17:86, 27:99], patch, cv2.TM_CCOEFF_NORMED).max()))
        result.append({'id': key, 'name': monster['name'], 'element': monster['element'], 'score': round(best, 4),
                       'asset': path.relative_to(ROOT).as_posix()})
    return sorted(result, key=lambda row: row['score'], reverse=True)


def main():
    OUT.mkdir(exist_ok=True)
    catalog_path = ROOT / 'data-reference/swarfarm/catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf8'))
    raw_evidence = json.loads((OUT / 'portrait-canonical-audit.json').read_text(encoding='utf8'))
    evidence = {a: {r['identity']: r for r in rows} for a, rows in raw_evidence.items()}
    report = {'date': '2026-11-03', 'mode': 'offline_saved_evidence_only',
              'catalog_sha256': hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
              'catalog_snapshot': catalog.get('snapshot'),
              'limitations': ['Saved profiles cover a subset of favorites, not a current complete account export.',
                              'Portrait atlas and family NCC scores are candidates, not live input certification.',
                              'No in-game favorites, team, DB, enabled/live_verified/automation_blocked flags changed.',
                              'Current 2026-11-03 inventory requires new full-list evidence, including hidden rows.'],
              'accounts': {}}
    lines = ['# 1·2번 월드아레나 즐겨찾기 저장자료 감사', '',
             '2026-11-03 오프라인 분석입니다. 게임 내 즐겨찾기·편성은 변경하지 않았습니다. 아래 숫자는 저장된 과거 자료이며 현재 전체 목록을 뜻하지 않습니다.', '',
             '1번의 풍 드래곤나이트 **Leo(16613)** 초상화가 불 **Laika(16612)** 로 저장되어 있던 오류를 교정했습니다. 두 계정의 자동 매칭 인증은 그대로 꺼져 있습니다.', '']
    for account in ('account1', 'account2'):
        profile_path = ROOT / f'profiles/world-arena-{account}.json'
        profile = json.loads(profile_path.read_text(encoding='utf8'))
        rows = []
        for rank, identity in enumerate(profile['favorites'], 1):
            monster = catalog['monsters'][identity]
            portrait_path = ROOT / profile['portraits'][identity]
            image = Image.open(portrait_path)
            family = family_scores(image, identity, catalog)
            source = evidence[account][identity]
            sift = source['sift']
            independent = sift.get('verified') is True and identity in sift.get('identities', [])
            skills = []
            for sid in monster['skill_ids']:
                skill = catalog['skills'][str(sid)]
                reasons = []
                if skill['passive']:
                    reasons.append('passive_never_click')
                elif skill['slot'] not in (1, 2, 3):
                    reasons.append('nonstandard_slot_not_mapped')
                elif skill['target'] == 'unknown':
                    reasons.append('target_unverified')
                if skill['slot'] > 1 and set(skill['review']) & {'linked_skill', 'special_resource_or_form'}:
                    reasons.append('form_or_linked_skill_needs_adapter')
                if skill.get('requires'):
                    reasons.append('requires_observed_context')
                icon = ROOT / profile['skill_icons'] / skill['icon_filename']
                skills.append({k: skill.get(k) for k in ('id', 'name', 'slot', 'passive', 'target', 'roles', 'review', 'requires')} |
                              {'icon_cached': icon.exists(), 'automatic_selection_restrictions': reasons})
            rows.append({'rank': rank, 'id': identity, 'name': monster['name'], 'element': monster['element'],
                         'portrait': profile['portraits'][identity],
                         'portrait_sha256': hashlib.sha256(portrait_path.read_bytes()).hexdigest(),
                         'local_label_review': 'consistent_with_saved_visual_and_family_asset' if family and family[0]['id'] == identity else 'needs_review',
                         'independent_feature_match': independent, 'live_identity_verified': False,
                         'sift': sift, 'atlas_candidates': source['aligned']['candidates'],
                         'elemental_family_candidates': family,
                         'small_family_margin': len(family) > 1 and family[0]['score']-family[1]['score'] < .04,
                         'transforms_to_catalog_id': monster.get('transforms_to'),
                         'transform_form_recognition_verified': False if monster.get('transforms_to') else None,
                         'skills': skills})
        total = 27 if account == 'account1' else 42
        saved = {'profile': profile_path.relative_to(ROOT).as_posix(), 'saved_profile_count': len(rows),
                 'past_total_favorites_reported': total, 'past_total_count_is_current': False,
                 'outside_saved_profile_count_against_past_total': total-len(rows),
                 'source': ['qa-native/world-arena-20261030/pick-first.png', 'qa-native/world-arena-20261031/account1-match2-last-pick.jpg'] if account == 'account1' else ['qa-native/battle-selection-20261101/account2-favorites-support.png'],
                 'current_full_roster_verified': False, 'offline_verified': profile.get('offline_verified'),
                 'new_in_game_registration_performed': False, 'monsters': rows}
        report['accounts'][account] = saved
        lines += [f'## {account[-1]}번', '', f'저장된 프로필 {len(rows)}종. 과거 즐겨찾기 표시 {total}종 대비 {total-len(rows)}종이 프로필 밖입니다. 현재 전체 등록 여부는 미확인입니다.', '',
                  '|ID|저장된 이름|속성|초상화 라벨 검토|남은 스킬 제약|', '|---|---|---|---|---|']
        for row in rows:
            gaps = []
            if row['small_family_margin']:
                gaps.append('동종 속성 점수 근접')
            if row['transforms_to_catalog_id']:
                gaps.append('변신 형태 미검증')
            if any('target_unverified' in s['automatic_selection_restrictions'] for s in row['skills']):
                gaps.append('일부 스킬 대상 미확인')
            if any('nonstandard_slot_not_mapped' in s['automatic_selection_restrictions'] for s in row['skills']):
                gaps.append('4번 슬롯 미지원')
            if any('requires_observed_context' in s['automatic_selection_restrictions'] for s in row['skills']):
                gaps.append('특수 상태 확인 필요')
            label = '공식 특징 대조 일치' if row['independent_feature_match'] else '저장 화면·공식 후보 일치'
            lines.append(f"|{row['id']}|{row['name']}|{row['element']}|{label}|{', '.join(gaps) or '실전 신원·사용 가능 상태 검증 필요'}|")
        lines += ['', '초상화 점수는 입력 허가가 아닙니다. 스킬 아이콘은 로컬에 저장되어 있어도 각 턴의 사용 가능 여부·대상·입력 ACK를 검증해야 합니다.', '']
    lines += ['## 다음 검증에 필요한 자료', '',
              '- 두 계정의 최신 즐겨찾기 전체 페이지: 숨겨진 행까지 포함한 목록과 체크 상태.',
              '- 같은 종의 다른 속성·형상변환은 세부 이름/원소와 실제 픽 화면을 교차 확인.',
              '- 지원/보유 몬스터별 픽·밴·리더 확정과 스킬·쿨타임·대상·변신의 실제 프레임.',
              '- 오프라인 재현이 통과해도 완전한 실전 경기 검증 전 30판 실행 완료로 보고하지 않음.', '']
    (OUT / 'favorites-audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    (OUT / '즐겨찾기-분석.md').write_text('\n'.join(lines), encoding='utf8')
    print(json.dumps({a: {'saved': d['saved_profile_count'], 'consistent_labels': sum(r['local_label_review'] != 'needs_review' for r in d['monsters']),
                          'uncertain_family_margins': [r['id'] for r in d['monsters'] if r['small_family_margin']],
                          'missing_skill_icons': sum(not s['icon_cached'] for r in d['monsters'] for s in r['skills'])}
                      for a, d in report['accounts'].items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
