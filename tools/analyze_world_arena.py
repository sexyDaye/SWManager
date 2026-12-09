"""Rebuild every recorded World Arena match from evidence frames (read-only).

Usage: python -X utf8 tools/analyze_world_arena.py [out.json]
"""
import glob
import json
import os
import sqlite3
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVID = os.path.join(ROOT, 'data-runtime', 'world-arena-evidence')


def names():
    cat = json.load(open(os.path.join(ROOT, 'data-reference/swarfarm/catalog.json'), encoding='utf-8'))
    rows = cat.get('monsters', cat) if isinstance(cat, dict) else cat
    out = {}
    if isinstance(rows, dict):
        rows = rows.values()
    for m in rows:
        if isinstance(m, dict) and m.get('com2us_id'):
            out[str(m['com2us_id'])] = {'name': m.get('name'), 'element': m.get('element'),
                                        'archetype': m.get('archetype')}
    return out


def results():
    c = sqlite3.connect(os.path.join(ROOT, 'data-runtime', 'world-arena.sqlite3'))
    return {r[0]: {'account': r[1], 'day': r[2], 'result': r[3]} for r in
            c.execute('select id,account,day,result from rta_matches')}


def rebuild(match_dir):
    m = {'match_id': os.path.basename(match_dir), 'own': [], 'opp_ids': {}, 'opp_slots': 0,
         'our_ban': None, 'our_ban_id': None, 'banned_ours': None, 'leader': None, 'first_pick': None,
         'own_turns': 0, 'targets': defaultdict(int), 'turn_frames': [], 'result_frame': None,
         'ban_known_ids': 0, 'skills': defaultdict(int)}
    for f in sorted(glob.glob(os.path.join(match_dir, '*.json'))):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            continue
        fr = d.get('frame') or {}
        st = d.get('stage') or fr.get('stage')
        act = d.get('action') or {}
        m['account'] = d.get('account') or m.get('account')
        for k, v in (fr.get('monster_ids') or {}).items():
            if k.startswith('opponent') and v:
                m['opp_ids'][k] = str(v)
        if fr.get('opponent'):
            m['opp_slots'] = max(m['opp_slots'], len(fr['opponent']))
        if st == 'pick' and m['first_pick'] is None and fr.get('own_turn'):
            m['first_pick'] = not fr.get('opponent')
        if st == 'ban':
            if fr.get('own'):
                m['own'] = [str(x) for x in fr['own']]
            m['ban_known_ids'] = max(m['ban_known_ids'], len([1 for k, v in (fr.get('monster_ids') or {}).items()
                                                              if k.startswith('opponent') and v]))
            if act.get('kind') == 'ban':
                m['our_ban'] = act.get('value')
        if st == 'leader':
            rem = [str(x) for x in fr.get('remaining') or []]
            if rem and m['own']:
                gone = [x for x in m['own'] if x not in rem]
                if gone:
                    m['banned_ours'] = gone[0]
            if act.get('kind') == 'leader':
                m['leader'] = str(act.get('value'))
        if st == 'turn' and fr.get('own_turn'):
            m['turn_frames'].append({'enemies': fr.get('enemies'), 'allies': fr.get('allies'),
                                     'actor': fr.get('actor_com2us_id'), 'action': act})
            if act.get('kind') == 'target':
                m['targets'][str(act.get('value'))] += 1
            if act.get('kind') == 'skill':
                m['skills'][(str(fr.get('actor_com2us_id')), str(act.get('value')))] += 1
        if st == 'result' and fr.get('result'):
            m['result_frame'] = fr['result']
    if m['our_ban']:
        m['our_ban_id'] = m['opp_ids'].get(m['our_ban'])
    return m


def main(out=None):
    nm = names()
    res = results()
    matches = []
    for d in glob.glob(os.path.join(EVID, '*')):
        if not os.path.isdir(d):
            continue
        m = rebuild(d)
        r = res.get(m['match_id'])
        m['result'] = (r or {}).get('result') or m['result_frame']
        m['day'] = (r or {}).get('day')
        if r:
            m['account'] = r['account']
        m['targets'] = dict(m['targets'])
        m['skills'] = {f'{a}:{s}': n for (a, s), n in m['skills'].items()}
        matches.append(m)
    if out:
        slim = [{k: v for k, v in m.items() if k != 'turn_frames'} for m in matches]
        json.dump({'names': {k: v['name'] for k, v in nm.items()}, 'matches': slim},
                  open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return nm, matches


def own_stats(matches, since=None):
    """Per account: fielded monsters (picked minus banned) and leaders -> [games, wins].

    2026-11-13: only matches on or after `since` (YYYY-MM-DD) count, so builds,
    rosters and policy changes of the last week drive the picks."""
    accounts = {}
    for m in matches:
        if m.get('result') not in ('victory', 'defeat') or len(m.get('own') or []) != 5:
            continue
        if since and (m.get('day') or '') < since:
            continue
        a = accounts.setdefault(m['account'], {'monsters': {}, 'leaders': {}, 'matches': 0})
        a['matches'] += 1
        win = m['result'] == 'victory'
        for x in set(m['own']) - {m.get('banned_ours')}:
            rec = a['monsters'].setdefault(x, [0, 0]); rec[0] += 1; rec[1] += win
        if m.get('leader'):
            rec = a['leaders'].setdefault(m['leader'], [0, 0]); rec[0] += 1; rec[1] += win
        # 2026-12-04 (user "조합별로 왜 졌는지" → qa-native/okjeol-loss-20261204): our result against each opponent
        # monster left after our ban (옥절 left 안젤라 in 21 games and won 3). Read by policy.ban (draft.own_ban).
        enemies = a.setdefault('enemies', {})
        left = set((m.get('opp_ids') or {}).values()) - {m.get('our_ban_id')}
        for x in left:
            rec = enemies.setdefault(str(x), [0, 0]); rec[0] += 1; rec[1] += win
        # 2026-12-07 (user "옥절의 승패를 판단할때 적 조합과 내조합을 고려해서 … 응 넣어"): our fielded monster x
        # against each opponent monster e left after our ban, key "x|e". Read by meta_stats.own_vs_delta.
        vs = a.setdefault('vs', {})
        for x in set(m['own']) - {m.get('banned_ours')}:
            for e in left:
                rec = vs.setdefault(f'{x}|{e}', [0, 0]); rec[0] += 1; rec[1] += win
    return accounts


if __name__ == '__main__':
    if '--own-stats' in sys.argv:
        from datetime import datetime
        _, ms = main()
        path = os.path.join(ROOT, 'data-runtime', 'world-arena-own-stats.json')
        from datetime import timedelta
        since = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
        json.dump({'generated': datetime.now().isoformat(timespec='seconds'), 'since': since,
                   'accounts': own_stats(ms, since)},
                  open(path, 'w', encoding='utf-8'), indent=1)
        print(path)
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else None)
