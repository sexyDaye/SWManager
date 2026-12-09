"""Build data-reference/dealer-profile.json: who deals the damage (design 25 §3, D1).

2026-11-25 user: "먼저 잡아야하는 딜러포지션의 몬스터(체력형, 공격형을 얘기하는게 아니라 딜작을 주는 몬스터들)는
최우선순위로 … 유저들이 주로 딜작을 해서 사용하는 몬스터들이 뭔지도 조사".

Evidence per monster (each 0..1), combined into dealer_score:
  kb       burst of the main damage skill (max skill level): multiplier x hits, AOE, DEF ignore,
           low-HP burst, cooldown reset / extra turn; scaled on ATK-equivalent (HP/DEF/SPD formulas are
           already ATK-equivalent in skill-kb 'multiplier').
  usage    real builds (D2: in-game 사용 정보/통계, observed rune sets) — filled when collected
  observed damage per enemy action seen in our matches (D4) — filled when collected
  manual   data-reference/dealer-overrides.json (meta knowledge; wins over the automatic tier)
Tiers: D1 핵심 딜러 / D2 딜러 / D3 보조 딜 / - (not a dealer). Base danger D1 40, D2 32, D3 24.
Also writes docs/design/dealer-review.md (World Arena focus table for review).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build_meta_stats import parse_packed  # noqa: E402

TIER_DANGER = {'D1': 40, 'D2': 32, 'D3': 24}
# Usage verdicts (data-reference/usage-builds.json from the in-game 통계 tab, slot 2/4/6 table of
# design 25 §11.3) -> usage evidence 0..1. Dealer builds use their measured dealer_usage share.
USAGE_SCORE = {'bruiser': 0.45, 'debuffer': 0.4, 'support': 0.1, 'unknown': None}
W_USAGE, W_KB = 0.55, 0.45
CONDITIONAL = ('self_destruct',)


def skill_burst(s, mech):
    """ATK-equivalent burst of one active damage skill on one target."""
    if s.get('passive') or not s.get('multiplier'):
        return 0.0
    hits = max(1, s.get('hits') or 1)
    per_hit_formula = hits > 1 and s['multiplier'] < 6       # swarfarm gives per-hit multipliers for multi-hit
    burst = s['multiplier'] * (hits if per_hit_formula else 1)
    if 'ignore_defense' in s.get('roles', []):
        burst *= 1.3
    lb = mech.get('low_hp_burst')
    if lb and lb.get('slot') == s['slot']:
        burst *= 1.25                                  # 드래곤나이트형: 체력 낮을수록 강함 + 30% 이하 방무
    fx = s.get('cooldown_effects', [])
    if 'reset' in fx or 'extra_turn' in fx:
        burst *= 1.15
    return round(burst, 2)


def kb_evidence(m):
    mech = m.get('mechanics', {})
    act = [s for s in m.get('skills', []) if not s.get('passive')]
    scored = [(skill_burst(s, mech), s) for s in act]
    scored = [x for x in scored if x[0] > 0]
    if not scored:
        return 0.0, None
    burst, main = max(scored, key=lambda x: x[0] * (1.15 if x[1].get('aoe') else 1.0))
    second = sorted((b for b, s in scored if s is not main), reverse=True)[:1]
    score = burst * (1.15 if main.get('aoe') else 1.0) + 0.25 * (second[0] if second else 0)
    return round(min(1.0, score / 14.0), 3), main


def tier_of(score):
    return 'D1' if score >= .72 else 'D2' if score >= .58 else 'D3' if score >= .45 else '-'


def build():
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    ov_path = ROOT / 'data-reference/dealer-overrides.json'
    overrides = json.loads(ov_path.read_text(encoding='utf8')).get('monsters', {}) if ov_path.exists() else {}
    try:
        usage = json.loads((ROOT / 'data-reference/usage-builds.json').read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        usage = {}
    out = {}
    for cid, m in kb.items():
        kbs, main = kb_evidence(m)
        ev = {'kb': kbs, 'usage': None, 'observed': None, 'manual': None}
        score = kbs
        u = usage.get(cid)
        if u:
            us = u.get('dealer_usage') if u.get('build') in ('dealer', 'hp_dealer', 'def_dealer') else USAGE_SCORE.get(u.get('build'))
            if us is not None:
                # In-game top-player builds (2-4-6 main stats) decide most; skill burst the rest.
                ev['usage'] = {'build': u.get('build'), 'score': round(us, 3), 'wa_main': u.get('wa_main')}
                score = W_USAGE * us + W_KB * kbs
        tier = tier_of(score)
        o = overrides.get(cid)
        if o:
            ev['manual'] = o.get('tier')
            tier = o.get('tier', tier)
        entry = {'name': m.get('name'), 'name_ko': m.get('name_ko'), 'tier': tier,
                 'danger': TIER_DANGER.get(tier), 'score': round(score, 3), 'evidence': ev}
        if main:
            entry['main_skill'] = {'slot': main['slot'], 'name_ko': main.get('name_ko'), 'name': main.get('name'),
                                   'cooldown': main.get('cooldown'), 'aoe': main.get('aoe'),
                                   'scale': main.get('scale', []), 'multiplier': main.get('multiplier'),
                                   'hits': main.get('hits')}
        if o and o.get('note'):
            entry['note'] = o['note']
        out[cid] = entry
    return out


def review(out):
    lk = ROOT / 'data-reference/lucksack-s39-p23'
    meta = parse_packed((lk / 'packed.txt').read_text(encoding='utf8'))['summary']
    names = json.loads((lk / 'names.json').read_text(encoding='utf8'))['names']
    rows = sorted(((cid, s['pick_rate']) for cid, s in meta.items() if s['pick_rate'] >= .01), key=lambda x: -x[1])
    lines = ['# 딜러 판정 검토표 (월드아레나 심판자 2+3 픽률 ≥ 1%)', '',
             '자동 생성: tools/build_dealer_profile.py. 근거 kb = 메인 스킬 만렙 버스트(배율×타수, 광역·방무·저체력 강화·쿨초/추가턴 보정). '
             '실사용(usage)·관측(observed)은 수집 후 채움. 수동 보정은 data-reference/dealer-overrides.json.', '',
             '| 픽률 | id | 이름 | 한글 | 등급 | 점수 | 빌드(2·4·6) | 메인 스킬 | 비례 | 쿨 | 광역 |', '|---|---|---|---|---|---|---|---|---|---|---|']
    for cid, pick in rows:
        e = out.get(cid) or {}
        ms = e.get('main_skill') or {}
        bu = (e.get('evidence') or {}).get('usage') or {}
        lines.append('| %.1f%% | %s | %s | %s | %s | %s | %s | %s %s | %s | %s | %s |' % (
            pick * 100, cid, names.get(cid, e.get('name')), e.get('name_ko') or '', e.get('tier', '?'), e.get('score', ''),
            ('%s %.2f' % (bu['build'], bu['score'])) if bu else '-',
            ms.get('slot', ''), ms.get('name_ko') or ms.get('name') or '', ','.join(ms.get('scale') or []),
            ms.get('cooldown') or '-', 'O' if ms.get('aoe') else ''))
    path = ROOT / 'docs/design/dealer-review.md'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return path, rows


if __name__ == '__main__':
    out = build()
    dst = ROOT / 'data-reference/dealer-profile.json'
    dst.write_text(json.dumps({'schema': 1, 'monsters': out}, ensure_ascii=False, indent=0), encoding='utf-8')
    path, rows = review(out)
    tiers = {}
    for cid, _ in rows:
        tiers[out.get(cid, {}).get('tier', '?')] = tiers.get(out.get(cid, {}).get('tier', '?'), 0) + 1
    print(dst, len(out), '| review', path, len(rows), tiers)
