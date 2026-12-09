"""One 옥절 World Arena match -> a complete audit record (design 31).

Sources (read only): data-runtime/wa-matchlog/<match>.jsonl (own-turn snapshots, our action, events since the previous
snapshot), data-runtime/draft-reasons/*.jsonl (pick/ban reasons), runtime.log (draft actions, leader, guard rejections,
stalls, focus switches ...). Output: wa_audit/logs/okjeol/matches/<day>/<HHMM>_<match8>_<result>.json/.md and one
row in matches.csv.
"""
import csv
import json
import re
import sys
from pathlib import Path

try:
    from wa_audit.common import (MATCHLOG, DRAFT, OUT, OKJEOL, load_jsonl, name, stamp, day, read_log, write_json)
except ImportError:                                   # run as a script from wa_audit/
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from wa_audit.common import (MATCHLOG, DRAFT, OUT, OKJEOL, load_jsonl, name, stamp, day, read_log, write_json)

PROTECT = {'invincible', 'invincibility', 'defend'}
SOFT_GUARD = {'shield', 'reflect', 'soul_protection', 'soulprotection', 'endure', 'immunity'}
ACTION = re.compile(r'world_arena action=(\w+) value=(\S+) stage=(\S+)')
LOG_KINDS = [
    ('draft_pick', re.compile(r'draft policy pick=(\d+) reason=(\S+)')),
    ('guard_reject', re.compile(r'RTA guard rejected (\w+): (\S+)')),
    ('stall', re.compile(r'world_arena stalled=(\w+)')),
    ('focus_switch', re.compile(r'focus switch: (.*)')),
    ('heal_rebound', re.compile(r'heal rebound: (.*)')),
    ('target_dropped', re.compile(r'enemy target (\S+) at (.*) dropped')),
    ('first_turn_hp', re.compile(r'first-turn enemy hp ([\d.]+) read as full \((.*)\)')),
    ('position_identity', re.compile(r'enemy positions: (.*)')),
    ('pool_edge', re.compile(r'pool edge origin failed')),
    ('worker_error', re.compile(r'worker error')),
    ('paused', re.compile(r'paused: (\S+)')),
]


def draft_records(match, around):
    """pick/ban records of this match from the draft-reasons day files around its start."""
    out = []
    days = {day(around - 86400), day(around), day(around + 86400)}
    for d in sorted(days):
        for r in load_jsonl(DRAFT / (d.replace('-', '') + '.jsonl')):
            if r.get('match_id') == match:
                out.append(r)
    return out


def log_events(start, end, who=OKJEOL):
    ev = []
    for _off, ts, level, account, msg in read_log(since=start, until=end):
        if account != who:
            continue
        m = ACTION.search(msg)
        if m:
            ev.append({'at': ts, 'kind': 'action', 'action': m.group(1), 'value': m.group(2), 'stage': m.group(3)})
            continue
        for kind, rx in LOG_KINDS:
            m = rx.search(msg)
            if m:
                ev.append({'at': ts, 'kind': kind, 'detail': m.groups() if m.groups() else msg[:160], 'level': level})
                break
    return ev


def enemy_view(e):
    buffs = set(e.get('buffs') or ())
    return {'uid': e.get('uid'), 'cid': e.get('cid'), 'name': e.get('name_ko') or name(e.get('cid')),
            'hp': round(e.get('hp') or 0, 3), 'threat': e.get('threat'), 'tier': e.get('tier'),
            'buffs': sorted(buffs), 'debuffs': sorted(e.get('debuffs') or ()), 'ready': e.get('ready') or {}}


def judge(snap, act):
    """Our target vs the board: rank by threat among hittable enemies, finish/protected flags."""
    tgt_uid = act.get('target_uid')
    enemies = [enemy_view(e) for e in snap.get('enemies') or []]
    alive = [e for e in enemies if e['hp'] > 0]
    hittable = [e for e in alive if not set(e['buffs']) & PROTECT] or alive
    ranked = sorted(hittable, key=lambda e: -(e['threat'] or 0))
    target = next((e for e in enemies if tgt_uid and e['uid'] == tgt_uid), None)
    out = {'target': target['name'] if target else None, 'target_uid': tgt_uid,
           'target_hp': target['hp'] if target else None, 'target_threat': target['threat'] if target else None,
           'target_rank': (ranked.index(target) + 1) if target in ranked else None,
           'top': ranked[0]['name'] if ranked else None, 'top_threat': ranked[0]['threat'] if ranked else None,
           'flags': []}
    if not tgt_uid:
        out['flags'].append('ally_or_no_target')
        return out
    if target is None:
        out['flags'].append('target_not_in_snapshot')
        return out
    if target['hp'] <= .3:
        out['flags'].append('finish')
    if out['target_rank'] and out['target_rank'] > 1 and 'finish' not in out['flags']:
        gap = (out['top_threat'] or 0) - (target['threat'] or 0)
        out['flags'].append('not_top_threat' if gap >= 3 else 'not_top_threat_small')
        out['threat_gap'] = round(gap, 2)
    hard = set(target['buffs']) & PROTECT
    soft = set(target['buffs']) & SOFT_GUARD
    if hard:
        out['flags'].append('hit_invincible')
    if soft:
        out['flags'].append('hit_guarded:' + ','.join(sorted(soft)))
    return out


def aftermath(snaps, i, result, target_uid):
    """Changes between our action in snapshot i and the next snapshot (its 'events' cover that interval)."""
    nxt = snaps[i + 1] if i + 1 < len(snaps) else None
    if nxt is None:
        return {'next': 'result', 'result': result}
    ev = nxt.get('events') or []
    now = {e.get('uid'): e for e in snaps[i].get('enemies') or []}
    later = {e.get('uid'): e for e in nxt.get('enemies') or []}
    out = {'next_turn': nxt.get('turn'), 'seconds': round((nxt.get('at') or 0) - (snaps[i].get('at') or 0), 1),
           'enemy_hp': {}, 'enemy_skills': [], 'ally_hp_loss': 0.0, 'big_hit': False,
           'buffs': [], 'debuffs_on_us': [], 'kills': [], 'allies_before': len(snaps[i].get('allies') or []),
           'allies_after': len(nxt.get('allies') or [])}
    for e in ev:
        k = e.get('kind')
        if k == 'enemy_hp':
            out['enemy_hp'][e.get('name_ko') or e.get('uid')] = e.get('delta')
        elif k in ('enemy_skill_seen', 'enemy_skill_inferred'):
            item = {'name': name(e.get('cid')), 'cid': e.get('cid'), 'slot': e.get('slot'),
                    'how': 'banner' if k == 'enemy_skill_seen' else 'inferred'}
            if not out['enemy_skills'] or {**out['enemy_skills'][-1], 'n': 0} != {**item, 'n': 0}:
                out['enemy_skills'].append({**item, 'n': 1})      # one banner seen on consecutive frames counts once
            else:
                out['enemy_skills'][-1]['n'] += 1
        elif k == 'ally_hp_loss':
            out['ally_hp_loss'] = round(out['ally_hp_loss'] + (e.get('total') or 0), 3)
            out['big_hit'] = out['big_hit'] or bool(e.get('big_hit'))
        elif k in ('enemy_buff_gained', 'enemy_buff_lost', 'ally_buff_gained'):
            out['buffs'].append({'kind': k, 'who': e.get('name_ko') or e.get('uid') or e.get('id'), 'buffs': e.get('buffs')})
        elif k == 'ally_debuff_gained':
            out['debuffs_on_us'].append({'who': e.get('id'), 'debuffs': e.get('debuffs')})
        elif k == 'power_change':
            out['balance'] = [(e.get('from') or {}).get('balance'), (e.get('to') or {}).get('balance')]
    after2 = {e.get('uid') for e in (snaps[i + 2].get('enemies') or [])} if i + 2 < len(snaps) else None
    for uid, e in now.items():
        gone = uid not in later or (later[uid].get('hp') or 0) <= 0
        # an enemy hidden by an effect for one snapshot is not a kill: it must stay gone in the one after
        if (e.get('hp') or 0) > 0 and gone and (after2 is None or uid not in after2):
            out['kills'].append(e.get('name_ko') or name(e.get('cid')))
        elif (e.get('hp') or 0) > 0 and gone:
            out.setdefault('hidden', []).append(e.get('name_ko') or name(e.get('cid')))
    if target_uid:
        tgt = later.get(target_uid)
        before = (now.get(target_uid) or {}).get('hp')
        out['target_hp_after'] = round(tgt.get('hp'), 3) if tgt and tgt.get('hp') is not None else None
        if before is not None and out['target_hp_after'] is not None:
            out['target_hp_change'] = round(out['target_hp_after'] - before, 3)
            if out['target_hp_change'] >= -0.005:
                out['target_no_drop'] = True
    return out


def build(match, accounts=(OKJEOL,)):
    """2026-11-30 17:25 (user: 다에·희옥 월드아레나 + 오늘자 로그 더 촘촘하게): any account in `accounts` gets the full
    record; 다에·희옥 go to their own folders (folder_of) and never into 옥절's outcome analysis (analyze.py)."""
    rows = load_jsonl(MATCHLOG / (match + '.jsonl'))
    snaps = [r for r in rows if 'turn' in r and 'enemies' in r]
    end_row = next((r for r in reversed(rows) if r.get('result')), None)
    if not snaps or not end_row:
        return None
    account = snaps[0].get('account') or end_row.get('account')
    account = account or OKJEOL
    if account not in accounts:
        return None
    t0 = snaps[0].get('at') or end_row.get('at')
    drafts = draft_records(match, t0)
    draft_at = [r.get('at') for r in drafts if r.get('at')]
    # the draft's own first record bounds the window (t0-240 reached the previous match's leader/result)
    start = (min(draft_at) - 20) if draft_at else t0 - 180
    end = (end_row.get('at') or snaps[-1].get('at')) + 10
    logs = log_events(start - 5, end, account)
    try:
        from rta_local.match_review import review
        rv = review(rows)
    except Exception as exc:                          # the audit never depends on one helper
        rv = {'error': repr(exc), 'damage_share': {}, 'threat_share': {}, 'names': {}, 'findings': []}

    picks = [r for r in drafts if r.get('kind') == 'pick']
    ban = next((r for r in drafts if r.get('kind') == 'ban'), None)
    lead_rec = next((r for r in reversed(drafts) if r.get('kind') == 'leader' and len(r.get('final_own') or ()) == 4), None)
    first_turn = snaps[0].get('at') or end
    leader = next((e['value'] for e in reversed(logs) if e['kind'] == 'action' and e['action'] == 'leader'
                   and e['at'] <= first_turn), None)
    # 2026-12-04 pick-plan 1-4: the opponents' five come from the ban record (all five slots, read at the ban), not from
    # what was visible at our last pick (4 when the opponent's 5th pick came after ours: 12-04 14/30 matches).
    ban_ids = [s.get('id') for s in (ban or {}).get('slots') or [] if s.get('id')]
    opp_ids = ban_ids if len(set(ban_ids)) == 5 else [str(c) for c in (picks[-1].get('opponents') if picks else []) or []]
    draft = {'our_picks': [], 'opponents': [name(c) for c in opp_ids], 'opponent_ids': opp_ids,
             'leader': name(leader) if leader and leader.isdigit() else leader, 'ban': None}
    for r in picks:
        cands = r.get('candidates') or []
        draft['our_picks'].append({
            'at': stamp(r.get('at')), 'pick': name(r.get('picked')), 'cid': r.get('picked'), 'reason': r.get('reason'),
            'rank': r.get('rank'), 'opponents_seen': [name(c) for c in r.get('opponents') or []],
            'top_candidates': [{'name': name(c.get('id')), 'score': c.get('individual'),
                                'answers': c.get('answers_enemy_threats'), 'heal_punish': c.get('heal_punish')}
                               for c in cands[:4]],
            'picked_score': next((c.get('individual') for c in cands if c.get('id') == r.get('picked')), None),
            'best_score': max((c.get('individual') or 0 for c in cands), default=None)})
    if ban:
        draft['ban'] = {'banned': name(ban.get('chosen_id')), 'cid': ban.get('chosen_id'),
                        'candidates': [{'name': name(s.get('id')), 'uncovered': s.get('uncovered'),
                                        'coverage_value': s.get('coverage_value'), 'data': s.get('data_threat')}
                                       for s in ban.get('slots') or []]}
    draft['scroll_pool'] = sum(1 for e in logs if e['kind'] == 'action' and e['action'] == 'scroll_pool')
    draft['auto_pick_suspected'] = any(e['kind'] == 'stall' and e['detail'][0] == 'screen_facts_unverified'
                                       and e['at'] < (snaps[0].get('at') or end) for e in logs)

    turns = []
    for i, s in enumerate(snaps):
        act = s.get('our_action') or {}
        j = judge(s, act)
        turns.append({'turn': s.get('turn'), 'at': stamp(s.get('at')), 'actor': name(s.get('actor')),
                      'skill_slot': act.get('slot'), 'skill_id': act.get('skill_id'), **j,
                      'power': (s.get('power') or {}).get('balance'),
                      'allies_hp': [round(a.get('hp') or 0, 2) for a in s.get('allies') or []],
                      'enemies': [{k: v for k, v in enemy_view(e).items() if k in ('name', 'hp', 'threat', 'buffs')}
                                  for e in s.get('enemies') or []],
                      'after': aftermath(snaps, i, end_row.get('result'), act.get('target_uid'))})

    def count(flag):
        return sum(1 for t in turns if any(f == flag or f.startswith(flag + ':') for f in t['flags']))
    guard = {}
    for e in logs:
        if e['kind'] == 'guard_reject':
            key = '%s:%s' % e['detail']
            guard[key] = guard.get(key, 0) + 1
    stalls = {}
    for e in logs:
        if e['kind'] == 'stall':
            stalls[e['detail'][0]] = stalls.get(e['detail'][0], 0) + 1
    ds = rv.get('damage_share') or {}
    ts = rv.get('threat_share') or {}
    first_threat = {}
    for s in snaps:
        for e in s.get('enemies') or []:
            if e.get('cid') and e['cid'] not in first_threat:
                first_threat[e['cid']] = e.get('threat') or 0
    rank_of = {c: i + 1 for i, c in enumerate(sorted(first_threat, key=lambda c: -first_threat[c]))}
    enemies = [{'cid': c, 'name': name(c), 'damage_share': ds.get(c, 0.0), 'threat_share': ts.get(c),
                'start_threat': first_threat.get(c), 'start_rank': rank_of.get(c)}
               for c in sorted(set(ds) | set(ts), key=lambda c: -ds.get(c, 0.0))]
    lethal = enemies[0] if enemies and enemies[0]['damage_share'] else None
    # 2026-12-04 pick-plan 1-4: our final four = the leader-stage record (picks minus the opponent's ban, 100% since
    # 12-01). The match log's our_team is only the monsters that took a turn (a monster killed before acting was
    # missing: 12-04 9/30 matches had fewer than four); it stays as 'acted'.
    acted = [str(c) for c in end_row.get('our_team') or []]
    final_ids = [str(c) for c in lead_rec['final_own']] if lead_rec else acted
    summary = {'result': end_row.get('result'), 'turns': len(turns), 'our_team': [name(c) for c in final_ids],
               'our_team_ids': final_ids, 'our_team_source': 'leader' if lead_rec else 'acted',
               'acted': [name(c) for c in acted], 'banned_by_opponent': (lead_rec or {}).get('banned_by_opponent'),
               'lethal': lethal, 'findings': rv.get('findings') or [],
               'not_top_threat': count('not_top_threat'), 'hit_invincible': count('hit_invincible'),
               'hit_guarded': count('hit_guarded'), 'target_no_drop': sum(1 for t in turns if t['after'].get('target_no_drop')),
               'unidentified_enemy_rows': sum(1 for s in snaps for e in s.get('enemies') or [] if not e.get('cid')),
               'guard_rejects': guard, 'stalls': stalls,
               'focus_switches': sum(1 for e in logs if e['kind'] == 'focus_switch'),
               'heal_rebounds': sum(1 for e in logs if e['kind'] == 'heal_rebound'),
               'targets_dropped': sum(1 for e in logs if e['kind'] == 'target_dropped')}
    return {'schema': 'wa_audit/okjeol-match/1', 'match': match, 'account': account, 'day': day(t0),
            'start': stamp(start), 'end': stamp(end_row.get('at')), 'summary': summary, 'draft': draft,
            'enemies': enemies, 'turns': turns,
            'log_events': [{**e, 'at': stamp(e['at'])} for e in logs if e['kind'] != 'action'],
            'actions': [{'at': stamp(e['at']), 'action': e['action'], 'value': e['value'], 'stage': e['stage']}
                        for e in logs if e['kind'] == 'action']}


def render_md(rec):
    s = rec['summary']; d = rec['draft']
    L = ['# %s %s %s (%s~%s)' % (rec['day'], rec['match'][:8], {'victory': '승', 'defeat': '패', 'draw': '무'}.get(s['result'], s['result']),
                                  rec['start'], rec['end'])]
    L.append('## 드래프트')
    L.append('- 상대: ' + ', '.join(d['opponents']) + ' · 밴: ' + str((d.get('ban') or {}).get('banned')) + ' · 리더: ' + str(d.get('leader'))
             + ' · 풀 넘기기 %d회%s' % (d['scroll_pool'], ' · 자동 픽 의심' if d['auto_pick_suspected'] else ''))
    for p in d['our_picks']:
        best = p['top_candidates'][0] if p['top_candidates'] else {}
        L.append('- %s 픽 %s (%s, 점수 %s / 최고 후보 %s %s)' % (p['at'], p['pick'], p['reason'], p['picked_score'],
                                                         best.get('name'), best.get('score')))
    L.append('## 적 (피해 몫 vs 시작 위협)')
    for e in rec['enemies']:
        L.append('- %s: 피해 %.0f%% · 위협 몫 %s · 시작 위협 %s(%s위)' % (
            e['name'], 100 * (e['damage_share'] or 0), '-' if e['threat_share'] is None else '%.0f%%' % (100 * e['threat_share']),
            e['start_threat'], e['start_rank']))
    L.append('## 요약')
    L.append('- 턴 %d · 최고 위협 아님 %d · 무적 대상 %d · 보호/반사 대상 %d · 대상 체력 안 줄어듦 %d · 미식별 적 행 %d'
             % (s['turns'], s['not_top_threat'], s['hit_invincible'], s['hit_guarded'], s['target_no_drop'], s['unidentified_enemy_rows']))
    L.append('- 가드 거절 %s · 멈춤 %s · 집중 전환 %d · 회복 반동 %d · 유령 대상 제외 %d'
             % (s['guard_rejects'] or 0, s['stalls'] or 0, s['focus_switches'], s['heal_rebounds'], s['targets_dropped']))
    for f in s['findings']:
        L.append('- ' + f)
    L.append('## 턴')
    for t in rec['turns']:
        a = t['after']
        skills = ', '.join('%s%s' % (x['name'], x['slot']) for x in a.get('enemy_skills') or [])
        L.append('- T%s %s %s S%s → %s(%s, 위협 %s·%s위)%s | 뒤: 대상 %s, 아군피해 %s%s%s%s' % (
            t['turn'], t['at'], t['actor'], t['skill_slot'], t['target'], t['target_hp'], t['target_threat'], t['target_rank'],
            (' [' + ','.join(t['flags']) + ']') if t['flags'] else '',
            a.get('target_hp_change', a.get('result', '-')), a.get('ally_hp_loss', '-'),
            ' 큰피해' if a.get('big_hit') else '', (' 처치 ' + ','.join(a['kills'])) if a.get('kills') else '',
            (' 적스킬 ' + skills) if skills else ''))
    return '\n'.join(L) + '\n'


CSV_FIELDS = ['day', 'end', 'match', 'result', 'our_picks', 'leader', 'ban', 'opponents', 'lethal', 'lethal_share',
              'lethal_start_rank', 'turns', 'not_top_threat', 'hit_invincible', 'hit_guarded', 'target_no_drop',
              'scroll_pool', 'auto_pick_suspected', 'guard_rejects', 'stalls']


def write(rec):
    s = rec['summary']
    folder = folder_of(rec.get('account')) / 'matches' / rec['day']
    base = '%s_%s_%s' % (rec['end'].replace(':', '')[:4], rec['match'][:8], s['result'])
    write_json(folder / (base + '.json'), rec)
    (folder / (base + '.md')).write_text(render_md(rec), encoding='utf8')
    path = folder_of(rec.get('account')) / 'matches.csv'
    known = set()
    if path.exists():
        with open(path, encoding='utf-8-sig') as fh:
            known = {row.get('match') for row in csv.DictReader(fh)}
    if rec['match'] not in known:
        new = not path.exists()
        with open(path, 'a', encoding='utf-8-sig', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            if new:
                w.writeheader()
            lethal = s.get('lethal') or {}
            w.writerow({'day': rec['day'], 'end': rec['end'], 'match': rec['match'], 'result': s['result'],
                        'our_picks': '/'.join(p['pick'] for p in rec['draft']['our_picks']), 'leader': rec['draft']['leader'],
                        'ban': (rec['draft'].get('ban') or {}).get('banned'), 'opponents': '/'.join(rec['draft']['opponents']),
                        'lethal': lethal.get('name'), 'lethal_share': lethal.get('damage_share'),
                        'lethal_start_rank': lethal.get('start_rank'), 'turns': s['turns'],
                        'not_top_threat': s['not_top_threat'], 'hit_invincible': s['hit_invincible'],
                        'hit_guarded': s['hit_guarded'], 'target_no_drop': s['target_no_drop'],
                        'scroll_pool': rec['draft']['scroll_pool'], 'auto_pick_suspected': rec['draft']['auto_pick_suspected'],
                        'guard_rejects': sum(s['guard_rejects'].values()), 'stalls': sum(s['stalls'].values())})
    return folder / (base + '.md')


def folder_of(account):
    """옥절 keeps wa_audit/logs/okjeol (the only folder analyze.py learns from); others logs/<account>."""
    return OUT / ('okjeol' if account in (None, OKJEOL) else account)


def finished_matches(since_day=None, accounts=(OKJEOL,)):
    """match ids of 옥절 matchlogs that have a result line (optionally from a day on)."""
    out = []
    for path in sorted(MATCHLOG.glob('*.jsonl'), key=lambda p: p.stat().st_mtime):
        rows = load_jsonl(path)
        if not rows or not any(r.get('result') for r in rows[-3:]):
            continue
        acc = next((r.get('account') for r in rows if r.get('account')), None)
        if acc not in accounts:
            continue
        at = next((r.get('at') for r in rows if r.get('at')), None)
        if since_day and at and day(at) < since_day:
            continue
        out.append(path.stem)
    return out


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='옥절 World Arena match audit')
    ap.add_argument('matches', nargs='*', help='match ids (default: all finished from --since)')
    ap.add_argument('--since', help='YYYY-MM-DD')
    a = ap.parse_args()
    ids = a.matches or finished_matches(a.since)
    for m in ids:
        rec = build(m)
        if rec:
            print(write(rec))
