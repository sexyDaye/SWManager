"""Recognition KPIs against ground truth (design 34, 2026-12-02). Read-only. All accounts (recognition data rule).

Ground truth per match = the ban-stage record (draft-reasons 'ban': five opponent ids, our ban) -> the four enemies
that really fought. Measured per account:
  R1 draft naming     ban stage: opponent slots named (of 5); pick stage: our first pick made with a visible
                      opponent pick still unnamed
  R2 enemy identity   battle snapshots: enemy rows with a monster id / rows whose id is NOT among the fielded four
                      (wrong name) / matches where a fielded enemy was never named
  R3 enemy count      first snapshot (our 1st action): 4 enemies read / 4 allies read
  R4 HP noise         enemy HP rising >= 0.25 between consecutive snapshots without a heal-type event
  R5 skill banner     enemy_skill_seen per enemy turn proxy (events per our turn)
  R6 input            wa_audit matches.csv guard_rejects / stalls per match
  R7 replays          replay-focus layout_ok share, named single-target actions per replay
Usage: .venv\\Scripts\\python.exe -X utf8 tools\\claude\\recog_kpi.py [--since YYYY-MM-DD] [--json out.json]
"""
import collections
import csv
import glob
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RT = os.path.join(ROOT, 'data-runtime')
ACCS = ('account1', 'account2', 'account3')
NAMES = {'account1': '다에', 'account2': '옥절', 'account3': '희옥'}


def jl(path):
    out = []
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def main():
    since = sys.argv[sys.argv.index('--since') + 1] if '--since' in sys.argv else None
    draft = collections.defaultdict(list)
    for f in sorted(glob.glob(os.path.join(RT, 'draft-reasons', '*.jsonl'))):
        if since and os.path.basename(f)[:8] < since.replace('-', ''):
            continue
        for j in jl(f):
            draft[(j.get('account'), j.get('match_id'))].append(j)
    truth = {}
    r1 = {a: collections.Counter() for a in ACCS}
    for (acc, m), evs in draft.items():
        if acc not in r1:
            continue
        bans = [e for e in evs if e['kind'] == 'ban']
        if bans:
            b = bans[-1]
            ids = [s.get('id') for s in (b.get('slots') or [])]
            r1[acc]['ban_records'] += 1
            r1[acc]['ban_named5'] += len([i for i in ids if i]) == 5
            if len(ids) == 5:
                truth[m] = set(i for i in ids if i != b.get('chosen_id'))
        picks = sorted((e for e in evs if e['kind'] == 'pick'), key=lambda e: e['at'])
        if len(picks) >= 3:
            g1, g2 = picks[1]['at'] - picks[0]['at'], picks[2]['at'] - picks[1]['at']
            if g1 < 2.5 and g1 < g2:
                r1[acc]['second_pick'] += 1
                r1[acc]['blind_first'] += not picks[0].get('opponents')
    r = {a: collections.Counter() for a in ACCS}
    for f in glob.glob(os.path.join(RT, 'wa-matchlog', '*.jsonl')):
        rows = jl(f)
        if not rows:
            continue
        acc = next((x.get('account') for x in rows if x.get('account')), None)
        res = next((x for x in rows if 'result' in x and 'turn' not in x), None)
        if acc not in r or not res:
            continue
        if since and time.strftime('%Y-%m-%d', time.localtime(res.get('at', 0))) < since:
            continue
        snaps = [x for x in rows if 'enemies' in x and x.get('turn', 0) >= 1]
        if not snaps:
            continue
        c = r[acc]
        c['matches'] += 1
        t = truth.get(res.get('match'))
        named_ids = set()
        for s in snaps:
            for e in s['enemies']:
                c['enemy_rows'] += 1
                if e.get('cid'):
                    c['enemy_named'] += 1
                    named_ids.add(str(e['cid']))
                    if t is not None:
                        c['enemy_named_checked'] += 1
                        c['enemy_wrong'] += str(e['cid']) not in t
        if t is not None:
            c['truth_matches'] += 1
            c['fielded'] += len(t)
            c['fielded_never_named'] += len(t - named_ids)
        first = snaps[0]
        c['first_enemy4'] += len(first['enemies']) == 4
        c['first_ally4'] += len(first.get('allies') or []) == 4
        prev = {}
        for s in snaps:
            heal = any((ev.get('type') or ev.get('kind')) in ('enemy_buff_gained',) for ev in s.get('events') or ())
            for e in s['enemies']:
                u = e.get('uid')
                h = e.get('hp')
                if u in prev and isinstance(h, (int, float)) and isinstance(prev[u], (int, float)):
                    c['hp_pairs'] += 1
                    if h - prev[u] >= .25 and not heal:
                        c['hp_jump'] += 1
                prev[u] = h
            c['our_turns'] += 1
            c['banner_seen'] += sum(1 for ev in s.get('events') or () if (ev.get('type') or ev.get('kind')) == 'enemy_skill_seen')
            c['banner_inferred'] += sum(1 for ev in s.get('events') or () if (ev.get('type') or ev.get('kind')) == 'enemy_skill_inferred')
    csvs = {'account1': 'account1', 'account2': 'okjeol', 'account3': 'account3'}
    r6 = {}
    for acc, folder in csvs.items():
        p = os.path.join(ROOT, 'wa_audit', 'logs', folder, 'matches.csv')
        if not os.path.exists(p):
            continue
        with open(p, encoding='utf-8-sig') as fh:
            rows = [x for x in csv.DictReader(fh) if not since or x['day'] >= since]
        num = lambda x, k: float(x.get(k) or 0)
        if rows:
            r6[acc] = (len(rows), sum(num(x, 'guard_rejects') for x in rows) / len(rows),
                       sum(num(x, 'stalls') for x in rows) / len(rows),
                       sum(num(x, 'target_no_drop') for x in rows) / len(rows))
    rep = jl(os.path.join(RT, 'replay-focus.jsonl')) if os.path.exists(os.path.join(RT, 'replay-focus.jsonl')) else []
    acts = collections.Counter(a['key'] for a in jl(os.path.join(RT, 'replay-actions.jsonl'))) if os.path.exists(
        os.path.join(RT, 'replay-actions.jsonl')) else {}
    pct = lambda a, b: '%.1f%%' % (100 * a / b) if b else '-'
    out = {}
    for acc in ACCS:
        c, d = r[acc], r1[acc]
        row = {
            'R1 밴 화면 상대 5명 이름': pct(d['ban_named5'], d['ban_records']),
            'R1 후픽 첫 픽 때 상대 픽 미인식': pct(d['blind_first'], d['second_pick']),
            'R2 전투 적 행 식별률': pct(c['enemy_named'], c['enemy_rows']),
            'R2 식별했는데 출전 명단에 없음(오인식)': pct(c['enemy_wrong'], c['enemy_named_checked']),
            'R2 출전 적 중 끝까지 미식별': pct(c['fielded_never_named'], c['fielded']),
            'R3 첫 턴 적 4마리 읽음': pct(c['first_enemy4'], c['matches']),
            'R3 첫 턴 아군 4마리 읽음': pct(c['first_ally4'], c['matches']),
            'R4 적 체력 급등(잡음) / 연속 판독': pct(c['hp_jump'], c['hp_pairs']),
            'R5 스킬 배너 인식 / 우리 턴': '%.2f' % (c['banner_seen'] / c['our_turns']) if c['our_turns'] else '-',
            '경기 수': c['matches'],
        }
        if acc in r6:
            n, g, s, nd = r6[acc]
            row['R6 판당 입력 거절 / 정체 / 피해 안 들어간 공격'] = '%.1f / %.1f / %.1f (n=%d)' % (g, s, nd, n)
        out[NAMES[acc]] = row
    lay = sum(1 for x in rep if x.get('layout_ok'))
    out['리플레이'] = {'R7 레이아웃 판독 성공': pct(lay, len(rep)),
                    'R7 리플레이당 이름 붙은 행동': '%.1f' % (sum(acts.values()) / max(1, len(acts))),
                    '리플레이 수(초점 기록)': len(rep)}
    for k, v in out.items():
        print('==', k)
        for kk, vv in v.items():
            print('  %-40s %s' % (kk, vv))
    if '--json' in sys.argv:
        with open(sys.argv[sys.argv.index('--json') + 1], 'w', encoding='utf-8') as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
