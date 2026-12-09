"""Expand the saved offline inventory without registering runtime/game favorites."""
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw

from tools.audit_world_arena_favorites import family_scores


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'qa-native/world-arena-20261103'
ELEMENT = {'Water': '물', 'Fire': '불', 'Wind': '풍', 'Light': '빛', 'Dark': '암'}
ROLE = {'attack': '공격', 'control': '행동 제어', 'strip': '강화 해제', 'debuff': '약화',
        'heal': '회복', 'self_heal': '자기 회복', 'cleanse': '약화 해제', 'immunity': '면역',
        'shield': '보호막', 'buff': '강화', 'revive': '부활', 'cooldown_reduce': '쿨타임 감소',
        'attack_bar': '게이지', 'regeneration': '지속 회복', 'hp_balance': '체력 균등화'}


def main():
    cat = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
    source = json.loads((OUT / 'visible-favorites-candidates.json').read_text(encoding='utf8'))
    report = {'analysis_date': '2026-11-03', 'current_live_inventory_verified': False,
              'game_or_runtime_favorites_changed': False, 'korean_name_policy': 'Only exact Hangul names present in the local catalogue; no translations invented.',
              'limitations': ['Checked marks were reviewed from saved images; no current UI was inspected.',
                              'Canonical image candidates and elemental-family scores are not input authorization.',
                              'Account1 combines two dates; the sum is not proof of a complete inventory at one instant.',
                              'Account2 shows31 checked slots of42 reported;11 selected entries are outside the saved viewport.'],
              'accounts': {}}
    lines = ['# 화면에 보이는 즐겨찾기 추가 분석', '',
             '2026-11-03 저장자료 분석. 게임 내 등록과 실행 프로필은 바꾸지 않았습니다. 체크 표시는 과거 화면에서 확인한 것이며 현재 상태를 뜻하지 않습니다.', '',
             '동일 초상화를 공유하는 여러 카탈로그 ID와 속성 점수가 근접한 항목은 확정하지 않았습니다. 아래 표는 후보명·역할 요약이며 실제 입력 인증이 아닙니다.', '']
    for account in ('account1', 'account2'):
        profile = json.loads((ROOT / f'profiles/world-arena-{account}.json').read_text(encoding='utf8'))
        keys = ('account1-support', 'account1-own') if account == 'account1' else ('account2-support',)
        rows = []
        for key in keys:
            for raw in source[key]:
                candidates = raw['atlas']['candidates']
                ids = candidates[0]['identities'] if candidates else []
                variants = []
                for identity in ids:
                    monster = cat['monsters'][identity]
                    skills = []
                    for sid in monster['skill_ids']:
                        s = cat['skills'][str(sid)]
                        skills.append({k: s.get(k) for k in ('id', 'name', 'slot', 'passive', 'target', 'roles', 'effects', 'review', 'requires', 'rules')} |
                                      {'icon_cached': (ROOT / profile['skill_icons'] / s['icon_filename']).exists()})
                    korean = [m['name'] for k, m in cat['monsters'].items()
                              if k[:-1] == identity[:-1] and k[-1] == identity[-1] and any('\uac00' <= ch <= '\ud7a3' for ch in m['name'])]
                    variants.append({'id': identity, 'name': monster['name'], 'element': monster['element'],
                                     'name_ko_from_catalog': list(dict.fromkeys(korean)),
                                     'canonical_asset': 'data-reference/swarfarm/icons/monsters/' + monster['image_filename'],
                                     'awaken_level': monster['awaken_level'], 'transforms_to': monster.get('transforms_to'),
                                     'skills': skills})
                family = family_scores(Image.open(ROOT / raw['source']).convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS).crop(raw['normalized_box']), ids[0], cat) if ids else []
                margin = candidates[0]['score']-candidates[1]['score'] if len(candidates) > 1 else None
                rows.append({'view': key, 'row': raw['row'], 'col': raw['col'], 'source': raw['source'],
                             'source_sha256': hashlib.sha256((ROOT / raw['source']).read_bytes()).hexdigest(),
                             'normalized_size': [1000, 562], 'normalized_box': raw['normalized_box'],
                             'checked_mark_reviewed_in_saved_image': True,
                             'candidate_ids': ids, 'candidate_id_is_unique': len(ids) == 1,
                             'resolved_live_id': None, 'catalog_alias_ambiguity': len(ids) != 1,
                             'needs_element_confirmation': margin is None or margin < .04,
                             'already_in_runtime_profile': any(i in profile['favorites'] for i in ids),
                             'atlas_candidates': candidates, 'sift_evidence': raw['sift'],
                             'elemental_family_candidates': family, 'candidate_catalog_variants': variants})
        aliases = [f"{r['view']}:{r['row']},{r['col']}" for r in rows if r['catalog_alias_ambiguity']]
        total = 27 if account == 'account1' else 42
        account_report = {'checked_slots_reviewed': len(rows), 'past_ui_favorite_count': total,
                          'same_instant_full_inventory_verified': False,
                          'not_in_partial_runtime_profile': sum(not r['already_in_runtime_profile'] for r in rows),
                          'catalog_alias_ambiguous_slots': aliases,
                          'element_confirmation_slots': [f"{r['view']}:{r['row']},{r['col']}" for r in rows if r['needs_element_confirmation']],
                          'not_visible_in_saved_viewport_against_past_total': max(0, total-len(rows)), 'slots': rows}
        report['accounts'][account] = account_report
        lines += [f'## {account[-1]}번', '',
                  f"과거 체크 {len(rows)}칸 분석, 실행 프로필 밖 {account_report['not_in_partial_runtime_profile']}칸. 동일 그림의 복수 ID {len(aliases)}칸은 미확정입니다.", '']
        if account == 'account1':
            lines += ['자료: `world-arena-20261030/favorites-support.png`의 지원 22칸과 `world-arena-20261031/account1-favorites.jpg`의 본인 5칸. 각각 27/80이 표시되지만 날짜가 달라 현재 전체 27종 확인으로 보지 않습니다.', '']
        else:
            lines += ['자료: `battle-selection-20261101/account2-favorites-support.png`. 42/80 중 현재 저장 화면에 체크된 31칸을 분석했고 나머지 11칸은 이름·ID를 알 수 없습니다.', '']
        lines += ['|행·열(0부터)|후보 이름·ID|속성|실행 프로필|추가 확인|역할 요약|', '|---|---|---|---|---|---|']
        sheet = Image.new('RGB', (900, ((len(rows)+7)//8)*150), '#202020')
        draw = ImageDraw.Draw(sheet)
        for n, row in enumerate(rows):
            variants = row['candidate_catalog_variants']
            names = list(dict.fromkeys(v['name'] for v in variants))
            ids = row['candidate_ids']
            roles = sorted({role for v in variants for s in v['skills'] for role in s['roles'] if not s['passive']})
            gaps = []
            if row['catalog_alias_ambiguity']:
                gaps.append('복수 ID 미확정')
            if row['needs_element_confirmation']:
                gaps.append('속성 추가 확인')
            if any(v.get('transforms_to') for v in variants):
                gaps.append('변신 미검증')
            source_image = Image.open(ROOT / row['source']).convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS)
            crop = source_image.crop(row['normalized_box'])
            crop_path = OUT / 'visible-portraits' / f"{row['view']}-{row['row']}-{row['col']}.png"
            crop_path.parent.mkdir(exist_ok=True)
            crop.save(crop_path)
            row['saved_crop'] = crop_path.relative_to(ROOT).as_posix()
            x, y = (n % 8)*112, (n // 8)*150
            sheet.paste(crop.resize((86, 86)), (x, y))
            draw.text((x, y+90), f"{row['row']},{row['col']} " + ('?' if gaps else 'candidate'), fill='white')
            draw.text((x, y+105), '/'.join(ids), fill='white')
            draw.text((x, y+120), '/'.join(names)[:18], fill='white')
            label = '/'.join(names) + ' (' + '/'.join(ids) + ')'
            element = '/'.join(sorted({ELEMENT.get(v['element'], v['element']) for v in variants}))
            lines.append(f"|{row['view'].replace(account+'-', '')} {row['row']},{row['col']}|{label}|{element}|{'기존' if row['already_in_runtime_profile'] else '추가 후보'}|{', '.join(gaps) or '실전 프레임 미검증'}|{', '.join(ROLE.get(r, r) for r in roles)}|")
        sheet.save(OUT / f'{account}-visible-favorites.png')
        lines += ['', '역할은 저장된 스킬 데이터의 효과 분류를 요약한 것으로 최적 조합·승률 평가가 아닙니다. 스킬별 대상·패시브·변신/연계 검토 사유는 JSON에 보존했습니다.', '']
    lines += ['한국어 이름은 로컬 카탈로그에 있는 항목만 JSON의 `name_ko_from_catalog`에 보존했습니다. 기존 몬스터 대부분은 영문명만 제공되어 임의 번역하지 않았습니다.', '']
    (OUT / 'visible-favorites-inventory.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    (OUT / '즐겨찾기-추가목록.md').write_text('\n'.join(lines), encoding='utf8')
    print(json.dumps({a: {k: d[k] for k in ('checked_slots_reviewed', 'not_in_partial_runtime_profile', 'catalog_alias_ambiguous_slots', 'not_visible_in_saved_viewport_against_past_total')}
                      for a, d in report['accounts'].items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
