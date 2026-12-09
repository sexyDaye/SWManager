"""Per-match review + online corrections for 옥절 (design 27, 2026-11-25).

User: "옥절계정은 한판한판 진행할때마다 실시간으로 무엇이문제인지 파악하고 파워밸런스도 보정치를 적용하도록 해야함."
Rule (AGENTS.md, same day): only 옥절's (weights.learning.outcome_accounts) results train anything.

review(lines)       one match log (data-runtime/wa-matchlog/<match>.jsonl) -> findings + damage shares
apply(review, ...)   folds one reviewed match into data-reference/power-corrections.json:
                     threat_adj[cid]  (EMA of observed damage share - predicted threat share, +-10)
                     calibration      p(win) = sigmoid(a + b * balance / 50), one logistic step per match
on_match_finished()  called (background thread) when the result line is written; 옥절 only.
"""
import json
import math
import os
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORRECTIONS = ROOT / 'data-reference' / 'power-corrections.json'
LOCK = threading.Lock()
ADJ_GAIN = 40.0      # damage-share miss -> threat points
ADJ_CAP = 10.0
ADJ_RATE = 0.25
ADJ_RATE_MANUAL = 0.10
CAL_RATE = 0.1


def _w(path, default):
    try:
        from rta_local.weights import w
        return w(path, default)
    except Exception:
        return default


def load_lines(path):
    return [json.loads(l) for l in Path(path).read_text(encoding='utf8').splitlines() if l.strip()]


def account_of(lines):
    for l in lines:
        if l.get('account'):
            return l['account']
    for l in lines:
        for e in l.get('enemies') or ():
            if e.get('uid'):
                return str(e['uid']).split(':')[0]
    return None


def review(lines):
    """Findings for one finished match. Pure function of the log lines."""
    snaps = [l for l in lines if 'enemies' in l]
    result = next((l['result'] for l in reversed(lines) if l.get('result') in ('victory', 'defeat', 'draw')), None)
    out = {'match': next((l.get('match') for l in lines if l.get('match')), None), 'account': account_of(lines),
           'result': result, 'snapshots': len(snaps), 'findings': [], 'damage_share': {}, 'threat_share': {},
           'names': {}, 'balances': []}
    if not snaps:
        return out
    # Predicted threat share: first snapshot where each identified enemy appears.
    first = {}
    for s in snaps:
        for e in s['enemies']:
            if e.get('cid') and e['cid'] not in first:
                first[e['cid']] = float(e.get('threat') or 0)
                out['names'][e['cid']] = e.get('name_ko') or _name(e['cid'])
    unknown = sum(1 for s in snaps for e in s['enemies'] if not e.get('cid'))
    total_enemy_rows = sum(len(s['enemies']) for s in snaps) or 1
    # Damage attribution: ally HP lost in a snapshot's interval -> enemies seen using skills in it.
    dealt, unattributed, total_loss = {}, 0.0, 0.0
    uid_cid = {e['uid']: e.get('cid') for s in snaps for e in s['enemies'] if e.get('uid') and e.get('cid')}
    blocked = 0
    flip = None
    prev_balance = None
    vanished_total = 0
    prev_allies = None
    # 2026-11-26 (8th/9th match): ally rows are partial per frame (2-3 of 4 read) and their ids are pixel
    # positions that jitter (ally@6:6 / @6:7 / @5:6), so neither list drops nor ids count deaths ('아군
    # 13명', '5명' with 4 allies). An ally is gone only when the most allies seen in the next WINDOW
    # snapshots falls below the previous such maximum; its loss is the mean HP last seen.
    # (09:36: the max is over the REST of the match, so a flicker never counts; the last WINDOW snapshots
    # are too short to prove a death.)
    WINDOW = 5
    def _ally_rows(snap):
        return [a for a in snap.get('allies') or [] if isinstance(a.get('hp'), (int, float))]
    counts = [len(_ally_rows(x)) for x in snaps]
    reach = [max(counts[i:]) for i in range(len(snaps))]   # most allies seen from here to the end
    vanish_at = {}
    last_hp = []
    for i in range(1, len(snaps)):
        rows = _ally_rows(snaps[i - 1])
        if rows:
            last_hp = [r['hp'] for r in rows]
        drop = reach[i - 1] - reach[i]
        if drop > 0 and i + WINDOW <= len(snaps):
            mean = sum(last_hp) / len(last_hp) if last_hp else 0.5
            vanish_at[i] = [mean] * drop
    for i, s in enumerate(snaps):
        ev = s.get('events') or []
        loss = sum(e.get('total', 0) for e in ev if e.get('kind') == 'ally_hp_loss')
        # 2026-11-26 08:41 loss: sealed (Jeogun '족자 가두기') or killed allies vanish from the list and were
        # never counted. A drop in visible allies counts their last HP as loss.
        gone = vanish_at.get(i, [])
        loss += sum(gone)
        vanished_total += len(gone)
        # Snapshots are written when the turn ends: the enemy skill that caused this loss can sit in this
        # or the next snapshot's events.
        def skill_users(events):
            # 2026-11-29: only attacking (non-passive) skills take the loss share (threat.skill_deals_damage).
            from rta_local.threat import skill_deals_damage
            rows = [(e.get('cid') or uid_cid.get(e.get('uid')), e.get('slot')) for e in events
                    if e.get('kind') in ('enemy_skill_seen', 'enemy_skill_inferred')]
            return [c for c, slot in rows if c and skill_deals_damage(c, slot)]
        users = skill_users(ev)
        if not users and loss and i + 1 < len(snaps):
            users = skill_users(snaps[i + 1].get('events') or [])
        if not users and loss:
            # 2026-11-26: an ambiguous banner read (enemy_skill_vote) is weak evidence but better than none.
            votes = [e.get('cid') for e in ev + ((snaps[i + 1].get('events') or []) if i + 1 < len(snaps) else [])
                     if e.get('kind') == 'enemy_skill_vote' and e.get('cid')]
            users = votes
        total_loss += loss
        if loss:
            if users:
                for u in users:
                    dealt[u] = dealt.get(u, 0.0) + loss / len(users)
            else:
                unattributed += loss
        blocked += sum(1 for e in ev if e.get('kind') == 'our_kit_blocked')
        bal = (s.get('power') or {}).get('balance')
        if isinstance(bal, (int, float)):
            out['balances'].append(bal)
            if prev_balance is not None and prev_balance >= 0 > bal and flip is None:
                flip = {'turn': s.get('turn'), 'big_hit': any(e.get('big_hit') for e in ev if e.get('kind') == 'ally_hp_loss'),
                        'events': sorted({e.get('kind') for e in ev} - {'power_change'})}
            prev_balance = bal
    # Our target vs the highest live threat that turn (our_action from the match log, 2026-11-25).
    off_target = []
    for s in snaps:
        act = s.get('our_action') or {}
        tgt = act.get('target_uid')
        alive = [e for e in s['enemies'] if (e.get('hp') or 0) > 0 and 'invincible' not in (e.get('buffs') or ())]
        if not tgt or not alive:
            continue
        hit = next((e for e in alive if e.get('uid') == tgt), None)
        top = max(alive, key=lambda e: e.get('threat') or 0)
        if hit is not None and (top.get('threat') or 0) - (hit.get('threat') or 0) >= 10 and (hit.get('hp') or 1) > .3:
            off_target.append((s.get('turn'), hit.get('name_ko') or hit.get('uid'), top.get('name_ko') or top.get('uid')))
    out['off_target'] = off_target
    tsum = sum(first.values()) or 1.0
    out['threat_share'] = {c: round(v / tsum, 3) for c, v in first.items()}
    dsum = sum(dealt.values())
    if dsum > 0:
        out['damage_share'] = {c: round(v / dsum, 3) for c, v in dealt.items()}
    for c in out['damage_share']:
        if out['names'].get(c) in (None, c, str(c)):
            out['names'][c] = _name(c)
    f = out['findings']
    if out['damage_share']:
        top = max(out['damage_share'], key=out['damage_share'].get)
        rank = sorted(first, key=lambda c: -first[c]).index(top) + 1 if top in first else None
        if rank and rank > 1 and out['damage_share'][top] >= .35:
            f.append('%s가 피해 %.0f%%를 냈는데 경기 시작 위협 순위 %d위 — 위협 과소평가'
                     % (out['names'].get(top, top), 100 * out['damage_share'][top], rank))
        for c, share in out['damage_share'].items():
            pred = out['threat_share'].get(c)
            if pred is not None and pred - share >= .25:
                f.append('%s 위협 몫 %.0f%%인데 실제 피해 %.0f%% — 과대평가' % (out['names'].get(c, c), 100 * pred, 100 * share))
    out['vanished'] = vanished_total
    if out['damage_share']:
        lethal = max(out['damage_share'], key=out['damage_share'].get)
        out['lethal'] = lethal
        f.insert(0, '가장 치명적: %s (피해 몫 %.0f%%%s)' % (
            out['names'].get(lethal, lethal), 100 * out['damage_share'][lethal],
            ', 아군 %d명 이탈/사망 구간' % vanished_total if vanished_total else ''))
    elif vanished_total:
        f.append('아군 %d명이 화면에서 사라짐(사망·봉인) — 원인 스킬 미인식' % vanished_total)
    if total_loss and unattributed / total_loss > .5:
        f.append('아군 피해 %.0f%%를 어느 적이 냈는지 모름(스킬 배너 미인식)' % (100 * unattributed / total_loss))
    if unknown / total_enemy_rows > .5:
        f.append('적 식별 실패 %.0f%% — 처치 순서가 기본값(20)으로 판단됨' % (100 * unknown / total_enemy_rows))
    if off_target:
        t, hit, top = off_target[0]
        f.append('최고 위협이 아닌 적을 친 턴 %d회(예: 턴 %s %s 대신 %s, 마무리 아님)' % (len(off_target), t, top, hit))
    if blocked:
        f.append('우리 스킬 봉쇄(면역·무적으로 쓸 스킬 없음) %d회' % blocked)
    if flip:
        f.append('파워밸런스 역전 턴 %s%s' % (flip['turn'], ' · 직전 큰 피해' if flip['big_hit'] else ''))
    if result == 'defeat' and not f:
        f.append('패배했지만 기록상 뚜렷한 원인 없음(기록 부족 가능)')
    return out


def _sigmoid(x):
    return 1 / (1 + math.exp(-max(-30, min(30, x))))


def load_corrections():
    try:
        return json.loads(CORRECTIONS.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {'schema': 1, 'threat_adj': {}, 'calibration': {'a': 0.0, 'b': 1.0, 'n': 0}, 'matches': []}


def apply(rv, data=None):
    """Fold one reviewed 옥절 match into the corrections (pure on `data`)."""
    data = data or load_corrections()
    adj = data.setdefault('threat_adj', {})
    for c in set(rv['threat_share']) | set(rv['damage_share']):
        if c not in rv['threat_share'] or not rv['damage_share']:
            continue
        target = max(-ADJ_CAP, min(ADJ_CAP, (rv['damage_share'].get(c, 0.0) - rv['threat_share'][c]) * ADJ_GAIN))
        cur = adj.get(c) or {'value': 0.0, 'n': 0}
        # 2026-11-29: a reviewer-set value (manual) drifted away in ~3 matches at 0.25 (슈타르크 +6 on 11-26 -> -6.9);
        # manual entries now move at 0.10 per match.
        rate = ADJ_RATE_MANUAL if cur.get('manual') else ADJ_RATE
        cur['value'] = round((1 - rate) * cur['value'] + rate * target, 3)
        cur['n'] += 1
        cur['name'] = rv['names'].get(c, c)
        adj[c] = cur
    cal = data.setdefault('calibration', {'a': 0.0, 'b': 1.0, 'n': 0})
    if rv['result'] in ('victory', 'defeat') and rv['balances']:
        y = 1.0 if rv['result'] == 'victory' else 0.0
        ga = gb = 0.0
        for bal in rv['balances']:
            x = bal / 50.0
            err = y - _sigmoid(cal['a'] + cal['b'] * x)
            ga += err
            gb += err * x
        k = len(rv['balances'])
        cal['a'] = round(cal['a'] + CAL_RATE * ga / k, 4)
        cal['b'] = round(cal['b'] + CAL_RATE * gb / k, 4)
        cal['n'] += 1
    data.setdefault('matches', []).append({'match': rv['match'], 'result': rv['result'], 'at': time.time(),
                                           'findings': rv['findings']})
    data['matches'] = data['matches'][-200:]
    data['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
    return data


def save(data):
    tmp = CORRECTIONS.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, CORRECTIONS)
    threat_adj.cache_clear()


_cache = {}


def threat_adj(cid):
    """Learned threat correction for a monster (0 when none)."""
    try:
        m = CORRECTIONS.stat().st_mtime
    except OSError:
        return 0.0
    if _cache.get('mtime') != m:
        _cache['mtime'] = m
        _cache['adj'] = {k: v.get('value', 0.0) for k, v in (load_corrections().get('threat_adj') or {}).items()}
    return float(_cache['adj'].get(str(cid), 0.0))


threat_adj.cache_clear = lambda: _cache.clear()


def category_mult(kind):
    """Design 28: learned multiplier for a threat kind (1.0 when none); re-read only when the file changes."""
    try:
        m = CORRECTIONS.stat().st_mtime
    except OSError:
        return 1.0
    if _cache.get('cat_mtime') != m:
        _cache['cat_mtime'] = m
        _cache['cat'] = dict(load_corrections().get('category_mult') or {})
    return float(_cache['cat'].get(kind, 1.0))


def win_chance(balance):
    """Power balance -> 옥절-calibrated win chance (0..1)."""
    cal = load_corrections().get('calibration') or {'a': 0.0, 'b': 1.0}
    return round(_sigmoid(cal['a'] + cal['b'] * balance / 50.0), 3)


def _name(cid):
    try:
        if not hasattr(_name, 'kp'):
            _name.kp = json.loads((ROOT / 'data-reference' / 'kill-priority.json').read_text(encoding='utf8'))['monsters']
        e = _name.kp.get(str(cid)) or {}
        return e.get('name_ko') or e.get('name') or str(cid)
    except Exception:
        return str(cid)


def draft_of(match):
    """Draft decisions with reasons for this match (data-runtime/draft-reasons, policy.write_draft_reason)."""
    out = {'picks': [], 'ban': None, 'opponents': []}
    folder = ROOT / 'data-runtime' / 'draft-reasons'
    for path in sorted(folder.glob('*.jsonl'))[-2:] if folder.exists() else ():
        for line in path.read_text(encoding='utf8').splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get('match_id') != match:
                continue
            if r.get('kind') == 'pick':
                out['picks'].append(r)
                out['opponents'] = r.get('opponents') or out['opponents']
            elif r.get('kind') == 'ban':
                out['ban'] = r
    return out


def misnamed_enemies(lines, draft, share=0.10):
    """2026-11-30 18:35 (user: 이름 오인식 — 경기마다 자동 검수해 학습에서 제외): enemy names the bot used in battle
    that the opponent did not draft, by the ban-screen record. Only with a COMPLETE record (4 fighters after our ban):
    an incomplete one (one slot unread) wrongly flagged correct names in the 18:10 visual check.
    Returns [(cid, share of named rows)] for names on >= `share` of the named rows."""
    ban = (draft or {}).get('ban') or {}
    fighters = {str(s.get('id')) for s in ban.get('slots') or () if s.get('id')} - {str(ban.get('chosen_id'))}
    if len(fighters) < 4:
        return []
    fam = {c[:-1] for c in fighters}
    counts = {}
    for l in lines:
        for e in l.get('enemies') or ():
            if e.get('cid'):
                counts[str(e['cid'])] = counts.get(str(e['cid']), 0) + 1
    total = sum(counts.values())
    if not total:
        return []
    return [(c, round(k / total, 3)) for c, k in counts.items() if c[:-1] not in fam and k / total >= share]


def draft_lines(d):
    lines = []
    if d['opponents']:
        lines.append('- 상대 픽: ' + ', '.join(_name(c) for c in d['opponents']))
    ko = _threat_ko()
    b = d['ban']
    team = (b or {}).get('team') or {}
    if team:
        rows = sorted(team.items(), key=lambda kv: -kv[1].get('gap', 0))[:5]
        lines.append('- 적 위협 vs 우리 대응: ' + ', '.join(
            '%s %d명(%s) 대응 %d%%%s' % (ko.get(k, k), len(v['sources']), '·'.join(_name(i) for i in v['sources']),
                                       round(100 * v['coverage']),
                                       (' ← ' + '·'.join(_name(i) for i in v['providers'])) if v['providers'] else '')
            for k, v in rows))
    for p in d['picks']:
        top = (p.get('candidates') or [{}])[0]
        me = next((c for c in p.get('candidates') or [] if c.get('id') == p.get('picked')), {})
        why = ', '.join(ko.get(k, k) for k in (me.get('answers_enemy_threats') or [])) or '-'
        if me.get('covers_gaps'):
            why += ' · 공백 메움: ' + ', '.join(ko.get(k, k) for k in me['covers_gaps'])
        if not p.get('opponents') and not me.get('answers_enemy_threats'):
            # 2026-11-27 (handoff 7-5): a first pick sees no opponent, so '대응 위협 -' read as 'no reason'.
            # Its real basis is our own record + meta + kit pressure.
            why = '첫 픽(상대 미공개) — 자기 전적 %.1f · 메타 %.1f · 압박 %.0f' % (
                me.get('data_base') or 0, me.get('meta_prior') or 0, me.get('pressure') or 0)
        vs = me.get('data_vs') or {}
        vs_txt = ', '.join('%s %+.0f' % (_name(k), v) for k, v in vs.items() if abs(v) >= 3) or '-'
        lines.append('- 픽 %s (후보 %s순위%s) · 대응 위협: %s · 상대별 데이터: %s · 개인점수 %.1f' % (
            _name(p.get('picked')), p.get('rank') or '?',
            '' if p.get('rank') == 1 else ', 1순위 ' + _name(top.get('id')) + ' 화면에 없음/선택 불가',
            why, vs_txt, me.get('individual') or 0))
    if b:
        slots = sorted(b.get('slots') or [], key=lambda s: -((s.get('coverage_value') or 0) + (s.get('data_threat') or 0)))
        chosen = next((s for s in slots if str(s.get('id')) == str(b.get('chosen_id'))), {})
        unc = chosen.get('uncovered') or {}
        reason = ('우리 대응 없는 위협 ' + ', '.join('%s %.0f' % (ko.get(k, k), v) for k, v in list(unc.items())[:3])
                  if unc else '대응 공백 없음')
        lines.append('- 밴 %s — %s · 데이터 %+.0f' % (_name(b.get('chosen_id')), reason, chosen.get('data_threat') or 0))
        lines.append('  - 후보(공백/데이터): ' + ', '.join(
            '%s %.0f/%+.0f' % (_name(s['id']), s.get('coverage_value') or 0, s.get('data_threat') or 0) for s in slots))
    if not lines:
        lines.append('- 드래프트 근거 기록 없음')
    return lines


def _threat_ko():
    try:
        from rta_local.policy import DraftPolicy
        return DraftPolicy.THREAT_KO
    except Exception:
        return {}


# Design 28 section 4: per-match threat-kind evidence -> category_mult (옥절 only).
DEBUFF_NAMES = {'defense_break', 'defbreak', 'def_break', 'bomb', 'buff_block', 'unrecoverable', 'brand',
                'atk_break', 'attack_break', 'glancing', 'slow', 'heal_block', 'oblivion', 'dot', 'cleanse_block', 'mark'}
LOCKOUT_NAMES = {'stun', 'freeze', 'sleep', 'cooltime', 'increase_cooltime', 'provoke', 'seal', 'silence'}
CATEGORY_RULES = {   # kind: (evidence key, threshold)
    'debuff': ('debuffs', 4), 'lockout': ('lockouts', 2), 'team_atb': ('tempo_gaps', 1),
    'opening': ('tempo_gaps', 1), 'burst': ('bursts', 2)}
CAT_LO, CAT_HI, CAT_UP, CAT_DOWN, SPREAD_ADJ, SPREAD_CAP = .7, 1.8, .15, .05, 1.0, 10.0


def category_evidence(lines):
    snaps = [l for l in lines if 'enemies' in l]
    ev = {'debuffs': 0, 'lockouts': 0, 'tempo_gaps': 0, 'longest_wait': 0.0, 'bursts': 0}
    prev_at = None
    for s in snaps:
        for e in s.get('events') or []:
            if e.get('kind') == 'ally_debuff_gained':
                names = {str(x).lower() for x in e.get('debuffs') or []}
                ev['lockouts'] += len(names & LOCKOUT_NAMES)
                ev['debuffs'] += len(names - LOCKOUT_NAMES)
            elif e.get('kind') == 'ally_hp_loss' and e.get('big_hit'):
                ev['bursts'] += 1
        at = s.get('at')
        if isinstance(at, (int, float)) and prev_at is not None:
            wait = at - prev_at
            ev['longest_wait'] = max(ev['longest_wait'], round(wait, 1))
            if wait >= 20:
                ev['tempo_gaps'] += 1      # 20 s+ between two of our turns: the enemy kept the tempo
        prev_at = at if isinstance(at, (int, float)) else prev_at
    return ev


def apply_categories(rv, ev, enemy_draft, data, policy_enemy=None):
    """Move category multipliers by this match's evidence; spread +1 to drafted enemies of a kind that hurt
    us when the caster is unknown (no banner). Returns the change lines for the report."""
    mult = data.setdefault('category_mult', {})
    adj = data.setdefault('threat_adj', {})
    out = []
    lost = rv['result'] == 'defeat'
    for kind, (key, need) in CATEGORY_RULES.items():
        if ev.get(key, 0) < need:
            continue
        old = float(mult.get(kind, 1.0))
        new = min(CAT_HI, old + CAT_UP) if lost else max(1.0, old - CAT_DOWN) if old > 1.0 else old
        if new != old:
            mult[kind] = round(new, 2)
            out.append('%s ×%.2f→×%.2f (%s %s)' % (_threat_ko().get(kind, kind), old, new, key, ev[key]))
        if lost and not rv['damage_share'] and policy_enemy:
            for cid in enemy_draft:
                if kind in (policy_enemy.get(str(cid)) or ()):
                    row = adj.setdefault(str(cid), {'value': 0.0, 'n': 0, 'name': _name(cid)})
                    auto = float(row.get('auto_category', 0.0))
                    if auto < SPREAD_CAP:
                        row['auto_category'] = round(auto + SPREAD_ADJ, 2)
                        row['value'] = round(float(row.get('value', 0.0)) + SPREAD_ADJ, 2)
                        out.append('%s +%.0f(%s, 시전자 미인식)' % (_name(cid), SPREAD_ADJ, _threat_ko().get(kind, kind)))
    return out


def lessons(rv, d):
    """Loss: likely causes and what changes next match (owner's feedback, user 2026-11-26)."""
    out = []
    if rv['damage_share']:
        top = max(rv['damage_share'], key=rv['damage_share'].get)
        adj = load_corrections().get('threat_adj', {}).get(top, {}).get('value')
        out.append('%s가 피해 %.0f%% — 처치 우선 보정 %s' % (
            rv['names'].get(top, _name(top)), 100 * rv['damage_share'][top], '%+.1f 적용됨' % adj if adj is not None else '기록 없음'))
        if d['ban'] and str(d['ban'].get('chosen_id')) != str(top) and str(top) in [str(c) for c in d['opponents']]:
            out.append('밴은 %s였는데 실제 위협은 %s — 비슷한 조합이면 %s 밴 후보로 검토' % (
                _name(d['ban'].get('chosen_id')), _name(top), _name(top)))
    low = [p for p in d['picks'] if (p.get('rank') or 1) > 2]
    if low:
        out.append('픽 %d개가 3순위 이하(1순위 후보가 화면에 없음) — 픽 풀 스크롤/즐겨찾기 점검' % len(low))
    if any('식별 실패' in f for f in rv['findings']):
        out.append('적 식별 부족 → 처치 순서가 기본값에 의존(배너·드래프트 평균 개선 확인)')
    if rv.get('off_target'):
        out.append('최고 위협이 아닌 적을 친 턴 %d회 → 대상 선택 로그 점검' % len(rv['off_target']))
    return out or ['뚜렷한 원인 없음 — 기록 부족 가능(배너·식별 확인)']


def write_digest(rv, d):
    """2026-11-29 (user: 토큰 적게 쓰는 효율적 피드백): one compact JSON line per 옥절 match in
    data-runtime/okjeol-digest.jsonl; tools/claude/okjeol_digest.py turns the last N into ~15 lines."""
    import json as _json, re as _re
    top = max(rv['damage_share'], key=rv['damage_share'].get) if rv['damage_share'] else None
    rank = None
    for f in rv['findings']:
        m = _re.search(r'시작 위협 순위 (\d+)위', f)
        if m and top and rv['names'].get(top, '') and rv['names'].get(top, '') in f:
            rank = int(m.group(1))
    idfail = next((int(m.group(1)) for f in rv['findings'] for m in [_re.search(r'적 식별 실패 (\d+)%', f)] if m), 0)
    ev = rv.get('category_evidence') or {}
    rec = {'at': time.strftime('%Y-%m-%d %H:%M'), 'match': rv['match'], 'result': rv['result'],
           'picks': [str(p.get('picked')) for p in d.get('picks') or []],
           'opponents': [str(c) for c in d.get('opponents') or []],
           'ban': str((d.get('ban') or {}).get('chosen_id') or ''),
           'damage': {str(c): round(v, 2) for c, v in rv['damage_share'].items()},
           'top': str(top or ''), 'top_rank': rank, 'idfail': idfail, 'off_target': len(rv.get('off_target') or []),
           'gaps20': ev.get('tempo_gaps'), 'lockouts': ev.get('lockouts'), 'bursts': ev.get('bursts')}
    path = ROOT / 'data-runtime' / 'okjeol-digest.jsonl'
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write(_json.dumps(rec, ensure_ascii=False) + '\n')


def write_report(rv):
    day = time.strftime('%Y-%m-%d')
    path = ROOT / 'docs' / 'okjeol' / ('review-%s.md' % day)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    d = draft_of(rv['match'])
    result = {'victory': '승', 'defeat': '패', 'draw': '무'}.get(rv['result'], rv['result'])
    with open(path, 'a', encoding='utf-8') as fh:
        if new:
            fh.write('# 옥절 판별 경기 분석 %s (설계 27, 자동 기록)\n\n' % day)
        dmg = ', '.join('%s %.0f%%' % (rv['names'].get(c, c), 100 * v)
                        for c, v in sorted(rv['damage_share'].items(), key=lambda kv: -kv[1])) or '-'
        body = ['## %s %s (%s)' % (time.strftime('%H:%M'), result, rv['match']), '### 밴픽 근거'] + draft_lines(d)
        body += ['### 전투', '- 적 피해 몫: %s' % dmg] + ['- ' + x for x in rv['findings']]
        if rv.get('frozen'):
            body += ['- 보정: 동결(설계 33 — 오프라인 기준 통과 전에는 위협·승률 보정을 바꾸지 않음)']
        ev = rv.get('category_evidence')
        if ev:
            # Design 28: what kind of threat hurt us this match, and how the kind weights moved.
            body += ['### 위협 종류 증거·보정',
                     '- 아군 디버프 %d회 · 행동불능/쿨증가 %d회 · 우리 턴 공백 20초+ %d회(최장 %.0f초) · 큰 피해 %d회' % (
                         ev['debuffs'], ev['lockouts'], ev['tempo_gaps'], ev['longest_wait'], ev['bursts'])]
            body += ['- 보정: ' + ('; '.join(rv.get('category_changes') or []) or '변화 없음')]
        if rv['result'] == 'defeat':
            body += ['### 패배 원인·다음 조치'] + ['- ' + x for x in lessons(rv, d)]
        fh.write('\n'.join(body) + '\n\n')
    try:
        write_digest(rv, d)
    except Exception:
        import logging
        logging.getLogger('swmanager').exception('okjeol digest record failed')
    if rv['result'] == 'defeat':
        # Cumulative loss ledger: one line per loss so patterns across days stay visible.
        ledger = ROOT / 'docs' / 'okjeol' / 'losses.md'
        first = not ledger.exists()
        with open(ledger, 'a', encoding='utf-8') as fh:
            if first:
                fh.write('# 옥절 패배 누적 기록 (설계 27, 자동)\n\n| 시각 | 경기 | 상대 | 우리 픽 | 밴 | 피해 1위 | 원인·조치 |\n|---|---|---|---|---|---|---|\n')
            top = max(rv['damage_share'], key=rv['damage_share'].get) if rv['damage_share'] else None
            fh.write('| %s | %s | %s | %s | %s | %s | %s |\n' % (
                time.strftime('%m-%d %H:%M'), rv['match'][:8], ' '.join(_name(c) for c in d['opponents']) or '-',
                ' '.join(_name(p.get('picked')) for p in d['picks']) or '-',
                _name(d['ban'].get('chosen_id')) if d['ban'] else '-', rv['names'].get(top, _name(top)) if top else '-',
                ' / '.join(lessons(rv, d)).replace('|', '/')))
    return path


def on_match_finished(log_path, account):
    """Background: review + correct + report, 옥절 only. Never raises into the game loop."""
    try:
        from rta_local.weights import outcome_accounts
        if account not in outcome_accounts():
            return None
        lines = load_lines(log_path)
        rv = review(lines)
        if rv['snapshots'] < 3 or rv['result'] not in ('victory', 'defeat', 'draw'):
            return None
        wrong = misnamed_enemies(lines, draft_of(rv['match']))
        if wrong:
            # a misnamed enemy would feed its damage into another monster's correction: learn nothing from it
            import logging
            logging.getLogger('swmanager').warning('%s match %s not learned: enemy names not in the opponent draft %s',
                                                   account, str(rv['match'])[:8], wrong)
            return None
        from rta_local.weights import corrections_frozen
        if corrections_frozen():
            # Design 33: corrections frozen at the 12-01 baseline — review and report only, learn nothing.
            rv['frozen'] = True
            write_report(rv)
            return rv
        with LOCK:
            data = apply(rv)
            try:
                d = draft_of(rv['match'])
                enemy_draft = [str(c) for c in d['opponents']
                               if str(c) != str((d['ban'] or {}).get('chosen_id'))]
                from rta_local.policy import DraftPolicy
                threats = {k: v['sources'] for k, v in ((d['ban'] or {}).get('team') or {}).items()}
                policy_enemy = {}
                for kind, srcs in threats.items():
                    for c in srcs:
                        policy_enemy.setdefault(str(c), set()).add(kind)
                ev = category_evidence(lines)
                rv['category_evidence'] = ev
                rv['category_changes'] = apply_categories(rv, ev, enemy_draft, data, policy_enemy)
            except Exception:
                import logging
                logging.getLogger('swmanager').exception('%s category review failed', account)
            save(data)
        write_report(rv)
        # 2026-11-26 user: "매판 끝나면 일시정지하고 피드백 및 분석 … 조정하고 진행해요" — hold this account's
        # next World Arena queue until the reviewer deletes the file (swmanager/world_arena_runtime hold).
        if _w('learning.review_hold', True):
            (ROOT / 'data-runtime' / ('WA_REVIEW_HOLD-%s' % account)).write_text(
                json.dumps({'match': rv['match'], 'result': rv['result'], 'at': time.time()}), encoding='utf-8')
        return rv
    except Exception:
        import logging
        logging.getLogger('swmanager').exception('%s match review failed', account)
        return None


def start(log_path, account):
    t = threading.Thread(target=on_match_finished, args=(log_path, account), daemon=True, name='match-review')
    t.start()
    return t
