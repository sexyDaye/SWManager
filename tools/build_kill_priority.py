"""Default kill-priority ("power balance" = how soon to kill) per monster (design 26 §2, 2026-11-25).

User: "각몬스터별로 기본적인 파워밸런스 … 빨리잡아야하는 척도 … 티어표와 딜러인지, 그리고 룬작이 딜작인지
여부를 참고해서 디폴트값으로 점수를 배정 … 폭주룬이 터지면 한턴에 두번공격하면서 쿨타임이 두번 돌수도".

base = 25*T (tier) + 30*K (dealer kit) + 15*B (damage rune build) + 20*U (non-damage threat) + 10*M (mechanics)
Also per monster: p_violent (violent-set share x proc), extra-turn skills with probability, tempo (speed share),
main skill and cooldowns, kill-chain skills. Every coefficient: power-weights.json `kill_priority.*` (weights.w).

Inputs (read only): lucksack S39 Punisher 2+3 packed summary, dealer-community.json, dealer-profile.json,
skill-kb.json (Korean merged), target-roles.json, swarfarm catalog, profiles/rta-local-account2.json favorites,
usage parse cache data-runtime/kill-priority/usage-parsed.json (tools/parse_usage.parse(); falls back to
data-reference/usage-builds.json).
Outputs: data-reference/kill-priority.json, docs/design/kill-priority-review.md
"""
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from rta_local.weights import w  # noqa: E402

REF = ROOT / 'data-reference'
COEF = {k: w('kill_priority.coef.' + k, v) for k, v in (('T', 25), ('K', 30), ('B', 15), ('U', 20), ('M', 10))}
COMMUNITY = {'S+': 1.0, 'S': .85, 'A': .65, 'B': .45, 'C': .3}
DEALER_K = {'D1': 1.0, 'D2': .7, 'D3': .4}
ROLE_U = {'reviver': 1.0, 'healer': .65, 'protector': .6, 'controller': .35, 'stripper': .35, 'booster': .4}
VIOLENT_PROC = w('violent.proc', 0.22)
SKILL_EXTRA_P = w('extra_turn.skill_p', 0.5)
# 2026-11-26 7th match (user: "물드가 광역기 써서 … 우리 턴이 잘 안오게"): Ereshion's AoE attack-gauge drain is tempo
# control like an AoE freeze.
DEBUFF_RES = {'cooldown_push': re.compile(r'(쿨타임을? ?\d? ?턴?씩? ?증가)'),
              'disable': re.compile(r'(기절|빙결|얼립니다|얼려|수면|행동 ?불능)'),
              'defense_break': re.compile(r'방어력을? ?(약화|감소)')}
AOE_CC_RE = re.compile(r'(적 모두|적 전체|모든 적).{0,60}(얼립니다|얼려|기절|수면|빙결|공격 게이지를? ?\d*%?씩? ?(흡수|감소))')
SEAL_RE = re.compile(r'(전투에서 이탈|봉인하여|전장에서 제외)')
PASSIVE_DMG_RE = re.compile(r'(피해|공격).{0,60}(추가|피해량|비례)|(추가|비례).{0,40}피해')
CHAIN_RE = re.compile(r'(죽으면|처치하면|죽이면|죽였을|처치 시).{0,40}(연이어|추가 턴|다시|한 번 더|공격 게이지가 가득)')
# 2026-12-06 (옥절 18:2x·18:29, user: "프리렌 딜에 엄청세고 … 빛속성 콜라보몹도 딜이엄청센데 파워밸류 왜이렇게 낮게"):
# a defense / damage-reduction ignoring attack is a dealer kit (water Frieren, Ian had no usage row -> K 0, base 19.5 / 10.8).
IGNORE_RE = re.compile(r'방어력을 ?(\d+% ?)?무시|피해를 경감시키는 강화 ?효과를 (모두 )?무시')
SIBLING_FACTOR = w('kill_priority.sibling_usage_factor', 0.8)
DEALER_BUILDS = ('dealer', 'hp_dealer', 'def_dealer')
# Rune set labels as OCR'd from the 통계 '룬 세트 종류' chart (Korean set names).
SET_KEYS = {'violent': ('폭주',), 'fatal': ('맹공',), 'rage': ('격노',), 'blade': ('칼날',), 'swift': ('신속',),
            'despair': ('절망',), 'will': ('의지',), 'shield': ('보호',), 'focus': ('집중',), 'vampire': ('흡혈',)}


def load(name):
    return json.loads((REF / name).read_text(encoding='utf8'))


def lucksack():
    from build_meta_stats import parse_packed
    return parse_packed((REF / 'lucksack-s39-p23/packed.txt').read_text(encoding='utf8'))['summary']


def usage_rows():
    cache = ROOT / 'data-runtime/kill-priority/usage-parsed.json'
    for path in (cache, REF / 'usage-builds.json'):
        if path.exists():
            data = json.loads(path.read_text(encoding='utf8'))
            return data.get('monsters', {}), str(path.relative_to(ROOT))
    return {}, None


def set_share(sets, key):
    labels = SET_KEYS[key]
    return round(sum(v for l, v in sets if l and any(k in l for k in labels)) / 100.0, 3)


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def tier_score(cid, meta, presence_rank, community):
    s = meta.get(cid)
    if not s:
        t = .15
    else:
        presence = presence_rank[cid]                                   # 0..1 percentile of pick+ban
        strength = .5 + (s['win_rate'] - .5) / .1
        if s['pick_rate'] < .01:                                       # small sample: shrink to 0.5
            strength = .5 + (strength - .5) * s['pick_rate'] / .01
        t = .6 * clamp(strength) + .4 * presence
    if community is not None:
        t = .7 * t + .3 * community
    return round(clamp(t), 3)


def extra_turn_skills(m):
    out = []
    for s in m.get('skills', []):
        if 'extra_turn' not in (s.get('cooldown_effects') or []):
            continue
        text = s.get('text_ko') or ''
        p = re.search(r'(\d{1,3})% 확률로[^.]{0,40}추가 턴', text)
        if p:
            prob = int(p.group(1)) / 100
        elif re.search(r'(죽으면|죽이면|처치|경우|면 추가 턴|할 때)', text):
            prob = SKILL_EXTRA_P                                       # conditional (kill, crit, ...)
        else:
            prob = 1.0 if text else SKILL_EXTRA_P
        out.append({'slot': s['slot'], 'p': round(prob, 2), 'passive': bool(s.get('passive'))})
    return out


def build():
    kb = load('skill-kb.json')['monsters']
    prof = load('dealer-profile.json')['monsters']
    roles = load('target-roles.json')['monsters']
    rules = load('skill-rules.json')
    rules = rules.get('monsters', rules)
    comm_raw = load('dealer-community.json')['tiers']
    cat = load('swarfarm/catalog.json')['monsters']
    cat = {str(m['com2us_id']): m for m in (cat.values() if isinstance(cat, dict) else cat)}
    favorites = {str(c) for c in json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8')).get('favorites', [])}
    meta = lucksack()
    usage, usage_src = usage_rows()

    order = sorted(meta, key=lambda c: meta[c]['pick_rate'] + (meta[c].get('ban_rate') or 0))
    presence_rank = {c: i / max(1, len(order) - 1) for i, c in enumerate(order)}
    # Community tier by English name: the page gives no element -> the most-picked element of that name.
    community = {}
    by_name = {}
    for cid, m in cat.items():
        by_name.setdefault(m['name'], []).append(cid)
    for tier, names in comm_raw.items():
        for name in names:
            cids = by_name.get(name) or []
            cids = [c for c in cids if (cat[c].get('awaken_level') or 0) >= 1]
            if cids:
                best = max(cids, key=lambda c: (meta.get(c) or {}).get('pick_rate', 0))
                community[best] = COMMUNITY.get(tier)

    violent_known = [set_share(u.get('sets') or [], 'violent') for u in usage.values() if u.get('sets')]
    violent_prior = round(statistics.median(violent_known), 3) if violent_known else .3

    by_kb_name = {}
    for c, mm in kb.items():
        by_kb_name.setdefault(mm.get('name'), []).append(c)

    out = {}
    for cid, m in kb.items():
        c = cat.get(cid)
        if not c or (c.get('awaken_level') or 0) < 1 or 'Homunculus' in m.get('name', ''):
            continue
        dp = prof.get(cid) or {}
        tr = roles.get(cid) or {}
        u = usage.get(cid)
        u_src = 'own' if u else None
        # Gap fill only for a monster with neither its own usage row nor a dealer tier (K would be 0 = support).
        gap = not u and dp.get('tier') not in DEALER_K
        if gap:
            # 2026-12-06: no usage row (collab / new element). The same monster in another element was read as a
            # dealer build (light Frieren 0.36) -> use it, discounted (runes of a sibling, not this one).
            sib = [usage[c] for c in by_kb_name.get(m.get('name'), ()) if c != cid and (usage.get(c) or {}).get('build') in DEALER_BUILDS]
            if sib:
                best = max(sib, key=lambda x: float(x.get('dealer_usage') or 0))
                u = dict(best, dealer_usage=round(float(best.get('dealer_usage') or 0) * SIBLING_FACTOR, 3))
                u_src = 'sibling'
        wa = (meta.get(cid) or {}).get('pick_rate', 0) >= .01 or cid in community or cid in favorites

        T = tier_score(cid, meta, presence_rank, community.get(cid))
        if not wa:
            T = min(T, .3)
        K = DEALER_K.get(dp.get('tier'), 0.0)
        # 2026-11-26 user: "암키가 딜러인데 왜 점수가 바네사는 62고 암키는 37이야". A kit whose damage sits in a
        # passive (Zeratu, multiplier 0 in the KB) was D3; the users' rune build proves the dealer role.
        if u and u.get('build') in ('dealer', 'hp_dealer', 'def_dealer'):
            du = float(u.get('dealer_usage') or 0)
            K = max(K, 1.0 if du >= .6 else .7 if du >= .4 else .4 if du >= .25 else 0.0)
        # Bombers (Seara / Giana ...): damage comes from bombs built on accuracy, so the usage table
        # calls them 'support'. A bomb kit is a D2-level dealer (design 25 §11.3 table, last row).
        partial_u = bool(u) and any(sum(v for _, v in (u.get(k) or [])) < 85 for k in ('slot4', 'slot6'))
        if partial_u and K == 0 and (u or {}).get('build') in ('dealer', 'hp_dealer', 'def_dealer'):
            kb_score = ((dp.get('evidence') or {}).get('kb') or 0)
            K = 1.0 if kb_score >= .7 else .7 if kb_score >= .45 else .4      # kit-only tier (usage unreadable)
        if gap and 'dealer' in (tr.get('roles') or ()):
            # 2026-12-06: no usage data at all and no dealer tier, but the role table calls it a dealer -> kit-only K
            # (was 0 = support: water Frieren / Ian threat 25 next to Sonia 54 while they did the damage).
            kb_score = ((dp.get('evidence') or {}).get('kb') or 0)
            ignore = any(IGNORE_RE.search(s.get('text_ko') or '') for s in m.get('skills', [])
                         if not s.get('passive') and 'attack' in (s.get('roles') or ()))
            K = max(K, 1.0 if kb_score >= .7 else .7 if (ignore or kb_score >= .45) else .4)
        bomb = any((v or {}).get('core') == 'bomb' for v in ((rules.get(cid) or {}).get('skills') or {}).values())
        if bomb:
            K = max(K, w('kill_priority.bomb_kit', 0.7))

        sets = (u or {}).get('sets') or []
        shares = {k: set_share(sets, k) for k in SET_KEYS} if sets else {}
        main = dp.get('main_skill') or {}
        partial = bool(u) and any(sum(v for _, v in (u.get(k) or [])) < 85 for k in ('slot4', 'slot6'))
        if u and u.get('build') not in (None, 'unknown'):
            B = float(u.get('dealer_usage') or 0)
            if partial:
                # 2026-11-25: ~11% of chart slots lost their biggest bar in OCR (e.g. Sonia slot4 sums to 25%).
                # Then dealer_usage is understated; fall back to the build label as a floor.
                B = max(B, {'dealer': .5, 'hp_dealer': .5, 'def_dealer': .5, 'bruiser': .3}.get(u.get('build'), .1))
            if u.get('build') == 'debuffer' and 'bomb' in json.dumps(main, ensure_ascii=False).lower():
                B = max(B, .5)
            B += .1 * clamp((shares.get('fatal', 0) + shares.get('rage', 0)) * 2)
            b_src = 'usage_partial' if partial else 'usage'
        else:
            B, b_src = K * .6, 'kit'
        if bomb and u:
            acc6 = sum(v for l, v in (u.get('slot6') or []) if l and ('적중' in l or l == 'acc')) / 100.0
            B = max(B, w('kill_priority.bomb_build', 0.6) * max(acc6, .5))
        if not wa and not (gap and cid not in meta):
            B *= .5          # 2026-12-06: only a monster the stats saw and rarely picked; no stats (collab / new) is not 'unused'
        B = round(clamp(B), 3)

        rl = [r for r in tr.get('roles', []) if r != 'dealer']
        vals = sorted((ROLE_U.get(r, 0) for r in rl), reverse=True)
        U = (vals[0] + .1 * sum(vals[1:])) if vals else 0.0
        if 'reviver' in rl:
            U = max(U, .9)
        # 2026-11-26 loss: Jeogun's '족자 가두기' sealed our monsters out of the battle (9th turn, power +21 -> -49).
        # Removing our units from the fight is as decisive as a revive -> utility floor 0.9.
        if any(SEAL_RE.search(s.get('text_ko') or '') for s in m.get('skills', []) if not s.get('passive')):
            U = max(U, .9)
        # 2026-11-26 5th loss: Jibala '마법의 시간' froze our whole team on turn 1 (+ cooldowns up), yet scored 29.9.
        if any(AOE_CC_RE.search(s.get('text_ko') or '') for s in m.get('skills', []) if not s.get('passive')):
            U = max(U, .8)
        # 2026-11-26 user: "적들이 쿨타임을밀거나 행동불능 방어력약화를거는 몬스터도 … 파워밸런스에 반영".
        # Count what the kit does to OUR team: cooldown push, disable (stun/freeze/sleep), defense break.
        hits = {k for s in m.get('skills', []) if not s.get('passive') for k, rx in DEBUFF_RES.items() if rx.search(s.get('text_ko') or '')}
        U = max(U, min(.85, .3 + .2 * len(hits))) if hits else U
        U += .1 * shares.get('despair', 0) * 2
        U = round(clamp(U), 3)

        effects = {e for s in m.get('skills', []) for e in (s.get('cooldown_effects') or [])}
        mech = m.get('mechanics') or {}
        chain = [s['slot'] for s in m.get('skills', []) if CHAIN_RE.search(s.get('text_ko') or '')]
        extra = extra_turn_skills(m)
        # 2026-11-26: damage in a passive (Zeratu 'Forbidden Power', Julianne, Narsha, Kristina, Zenitsu …) has no
        # skill multiplier, so the live skill part misses it — counted here as a mechanic (audit: 15 WA monsters).
        passive_dmg = [s['slot'] for s in m.get('skills', []) if s.get('passive') and PASSIVE_DMG_RE.search(s.get('text_ko') or '')]
        M = (.3 * bool(extra) + .3 * ('reset' in effects) + .2 * bool({'self_revive', 'fatal_survival'} & set(tr.get('survival', [])))
             + .2 * bool(mech.get('low_hp_burst')) + .2 * bool(chain) + .15 * ('enemy_increase' in effects)
             + .1 * ('reduce' in effects) + .3 * bool(passive_dmg and K > 0))
        M = round(clamp(M), 3)

        parts = {'T': round(COEF['T'] * T, 1), 'K': round(COEF['K'] * K, 1), 'B': round(COEF['B'] * B, 1),
                 'U': round(COEF['U'] * U, 1), 'M': round(COEF['M'] * M, 1)}
        base = round(clamp(sum(parts.values()), 0, 100), 1)
        sealer = any(SEAL_RE.search(s.get('text_ko') or '') for s in m.get('skills', []) if not s.get('passive'))
        if ('reviver' in rl or sealer) and base < w('kill_priority.reviver_floor', 50.0):
            # Design 24/25 user rule: a reviver stays top priority, level with a core dealer.
            parts['reviver_floor'] = round(w('kill_priority.reviver_floor', 50.0) - base, 1)
            base = w('kill_priority.reviver_floor', 50.0)

        violent = shares.get('violent') if sets else None
        if violent is not None and sum(v for _, v in sets) < 85:
            violent = max(violent, violent_prior)        # the missing bar may be a violent combo
        p_violent = round((violent if violent is not None else violent_prior) * VIOLENT_PROC, 3)
        spd2 = sum(v for l, v in ((u or {}).get('slot2') or []) if l and ('속도' in l or l == 'spd')) / 100.0
        speed = (c.get('base_stats') or {}).get('speed') or 100
        tempo = round(clamp(.6 * spd2 + .4 * clamp((speed - 90) / 30)), 3) if u else round(.4 * clamp((speed - 90) / 30), 3)

        out[cid] = {
            'name': m.get('name'), 'name_ko': m.get('name_ko') or dp.get('name_ko') or (usage.get(cid) or {}).get('name_ko') or m.get('name'), 'element': m.get('element'),
            'wa_focus': bool(wa), 'pick_rate': (meta.get(cid) or {}).get('pick_rate'), 'win_rate': (meta.get(cid) or {}).get('win_rate'),
            'ban_rate': (meta.get(cid) or {}).get('ban_rate'), 'community_tier': community.get(cid),
            'dealer_tier': dp.get('tier'), 'bomb_kit': bomb, 'build': (u or {}).get('build'), 'usage_source': u_src, 'dealer_usage': (u or {}).get('dealer_usage'),
            'base': base, 'parts': parts, 'raw': {'T': T, 'K': K, 'B': B, 'U': U, 'M': M}, 'b_source': b_src,
            'sets': shares, 'p_violent': p_violent, 'p_violent_source': 'usage' if violent is not None else 'median_prior',
            'extra_turn_skills': extra, 'kill_chain_slots': chain, 'passive_damage_slots': passive_dmg, 'tempo': tempo,
            'main_skill': {k: main.get(k) for k in ('slot', 'name_ko', 'cooldown', 'scale', 'aoe')} if main else None,
            'cooldowns': {str(s['slot']): s.get('cooldown') for s in m.get('skills', []) if not s.get('passive') and s.get('cooldown')},
            'cooldown_effects': sorted(effects),
        }
    return out, {'usage_source': usage_src, 'usage_rows': len(usage), 'violent_prior_share': violent_prior,
                 'community_mapped': len(community)}


def review(data, info):
    rows = sorted((v for v in data.values() if v['wa_focus']), key=lambda v: -v['base'])
    lines = ['# 처치 우선 점수(기본값) 검수 표 — 설계 26', '',
             '자동 생성: `tools/build_kill_priority.py`. 점수 = 25·티어 + 30·딜러 키트 + 15·룬작(딜작) + 20·딜 외 위협 + 10·메커니즘 (0~100).',
             '폭주 = 통계 룬 세트 폭주 비율, 추가 턴 확률 = 폭주 비율 × 0.22 (+ 추가 턴 스킬). 쿨 = 만렙 쿨(슬롯:턴).',
             '사용 정보 출처: %s (%d마리), 폭주 비율 없음 → 중앙값 %.2f 가정. 대상: 월드아레나 중점(픽률 ≥1%%·커뮤니티 티어·옥절 즐겨찾기) %d마리.'
             % (info['usage_source'], info['usage_rows'], info['violent_prior_share'], len(rows)), '',
             '| 순위 | 이름 | 점수 | 티어 | 딜러 | 룬작 | 딜외 | 메커 | 딜러등급 | 빌드(딜작%) | 폭주 | 추가 턴 확률(폭주·스킬) | 메인 스킬(쿨) | 쿨 | 픽률 | 승률 |',
             '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for i, v in enumerate(rows, 1):
        p = v['parts']
        ms = v['main_skill'] or {}
        main = '%s(%s)' % (ms.get('name_ko') or '-', ms.get('cooldown') or '-') if ms else '-'
        cds = ' '.join('%s:%s' % kv for kv in v['cooldowns'].items())
        build = '%s(%s)' % (v['build'] or '-', '%.0f' % (100 * v['dealer_usage']) if v['dealer_usage'] is not None else '-')
        viol = ('%.0f%%' % (100 * v['sets'].get('violent', 0))) if v['sets'] else '?'
        extra = ' '.join('%s번%.0f%%' % (x['slot'], 100 * x['p']) for x in v['extra_turn_skills'])
        lines.append('| %d | %s | **%.1f** | %.1f | %.1f | %.1f | %.1f | %.1f | %s | %s | %s | %.3f%s | %s | %s | %s | %s |' % (
            i, v['name_ko'] or v['name'], v['base'], p['T'], p['K'], p['B'], p['U'], p['M'], v['dealer_tier'] or '-', build, viol,
            v['p_violent'], (' · 스킬 ' + extra) if extra else '', main, cds,
            '%.1f%%' % (100 * v['pick_rate']) if v['pick_rate'] else '-', '%.1f%%' % (100 * v['win_rate']) if v['win_rate'] else '-'))
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    data, info = build()
    (REF / 'kill-priority.json').write_text(json.dumps({'schema': 1, 'design': 'docs/design/26-kill-priority-score.md',
                                                        'info': info, 'coef': COEF, 'monsters': data},
                                                       ensure_ascii=False, indent=1), encoding='utf-8')
    (ROOT / 'docs/design/kill-priority-review.md').write_text(review(data, info), encoding='utf-8')
    focus = sorted((v for v in data.values() if v['wa_focus']), key=lambda v: -v['base'])
    print('monsters', len(data), 'wa focus', len(focus), info)
    for v in focus[:25]:
        print('%5.1f %-10s %s %s viol=%s pV=%.3f' % (v['base'], v['name_ko'], v['parts'], v['dealer_tier'], v['sets'].get('violent'), v['p_violent']))
