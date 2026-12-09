"""옥절(account2) 픽·조합·인식 KPI — docs/okjeol/pick-plan-20261204.md 0단계.

읽기 전용(기본). 판 기록과 드래프트 근거만 읽는다.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_pick_audit.py [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--log]
  --log  : 요약 한 줄을 data-runtime/okjeol-pick-kpi.jsonl 에 덧붙임(그 밖의 파일은 쓰지 않음)
  --json : 전체 결과를 JSON으로 출력

출력
 K1 엔진 1순위 픽 실행률(일별) + 놓친 픽 분해(탐색 시도 여부·점수차) + 자주 놓친 몬스터
 K2 게임 자동(랜덤) 픽 판: 매칭~밴 사이 우리 픽 입력이 5개 미만
 K3 판 기록 완전성: 우리 픽 5 · 최종 4(리더 기록과 일치) · 상대 5(밴 기록 기준)
 K4 보유 활용: favorites 별 픽·최종팀·승률·1순위 횟수·룬 데이터 유무, 0픽/표본 부족 수
 K5 상대 몬스터: 남겼을 때 승률·우리가 밴한 비율(8판+)
 K6 드래프트 점수 → 승패 AUC(시간순 앞/뒤 구간, 점수 항목별)

데이터: data-runtime/draft-reasons/*.jsonl(픽·밴·리더 근거, cid), wa_audit/logs/okjeol/matches/*/*.json(결과·행동),
        profiles/rta-local-account2.json(favorites), data-runtime/account2-wa-builds.json(룬).
승패 데이터는 옥절만(AGENTS.md).
"""
from __future__ import annotations

import argparse
import collections as C
import datetime as D
import glob
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ACC = 'account2'
SPLIT = '2026-12-02'          # K6 시간순 분할(앞 = 11-26~12-01, 뒤 = 12-02~)
MIN_SAMPLE = 8                # K4 '실전 표본 있음' 기준(최종 4마리 판수)


def _load_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding='utf8'))
    except Exception:
        return default


_KP = (_load_json(ROOT / 'data-reference/kill-priority.json', {}) or {}).get('monsters', {})
_KB = (_load_json(ROOT / 'data-reference/skill-kb.json', {}) or {}).get('monsters', {})
_CAT = _load_json(ROOT / 'data-reference/swarfarm/catalog.json', {}) or {}
_CAT = _CAT.get('monsters', _CAT)
_EL = {'Fire': '불', 'Water': '물', 'Wind': '풍', 'Light': '빛', 'Dark': '암'}


def nm(cid, element=True):
    cid = str(cid)
    e = _KP.get(cid) or _KB.get(cid) or {}
    base = e.get('name_ko') or (_CAT.get(cid) or {}).get('name') or cid
    el = _EL.get((_CAT.get(cid) or {}).get('element'), '') if element else ''
    return el + base if el and not base.startswith(el) else base


def day_of(ts):
    return D.datetime.fromtimestamp(ts).strftime('%Y-%m-%d')


def load_reasons():
    rows = []
    for f in sorted(glob.glob(str(ROOT / 'data-runtime/draft-reasons/*.jsonl'))):
        with open(f, encoding='utf8') as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get('account') == ACC and r.get('match_id'):
                    rows.append(r)
    return rows


def load_matches():
    out = {}
    for f in sorted(glob.glob(str(ROOT / 'wa_audit/logs/okjeol/matches/*/*.json'))):
        d = _load_json(f)
        if d and d.get('match') and d.get('summary', {}).get('result') in ('victory', 'defeat'):
            out[d['match']] = d
    return out


def own_pick_inputs(d, prev_end):
    """Distinct pick inputs between this match's last queue action and its first ban (None if unknown).
    Fewer than 5 = the game picked for us (time out). The match file's action window overlaps the previous match,
    so the window starts after the previous match's end."""
    acts = d.get('actions') or []
    bans = [a['at'] for a in acts if a.get('action') == 'ban' and a['at'] > prev_end and a['at'] <= (d.get('end') or '99')]
    if not bans:
        return None
    q = [a['at'] for a in acts if a.get('action') == 'queue' and a['at'] < bans[0]]
    if not q:
        return None
    return len({a['value'] for a in acts if a.get('action') == 'pick' and q[-1] < a['at'] <= bans[0]})


def auc(scores, labels):
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + .5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def build(since=None, until=None):
    reasons = load_reasons()
    matches = load_matches()
    fav = [str(x) for x in (_load_json(ROOT / 'profiles/rta-local-account2.json', {}) or {}).get('favorites', [])]
    builds = _load_json(ROOT / 'data-runtime/account2-wa-builds.json', {}) or {}
    rune_ids = {str(u.get('master')) for u in builds.get('units', []) if u.get('rune_count')}

    by_match = C.defaultdict(lambda: {'pick': [], 'ban': [], 'leader': []})
    for r in reasons:
        if r.get('kind') in ('pick', 'ban', 'leader'):
            by_match[r['match_id']][r['kind']].append(r)

    def keep(day):
        return (not since or day >= since) and (not until or day <= until)

    # ---- K1 / K2 / K3 per match
    days = C.defaultdict(C.Counter)
    missed = C.Counter()            # top1 cid that was not picked
    missed_sought = C.Counter()
    gaps = C.defaultdict(list)
    match_rows = []
    prev = None
    for mid, d in sorted(matches.items(), key=lambda kv: (kv[1]['day'], kv[1].get('end') or '')):
        prev_end = prev['end'] if prev and prev['day'] == d['day'] and prev.get('end') else '00:00:00'
        prev = d
        day = d['day']
        if not keep(day):
            continue
        win = d['summary']['result'] == 'victory'
        rs = by_match.get(mid, {'pick': [], 'ban': [], 'leader': []})
        acts = d.get('actions') or []
        scroll_at = [a['at'] for a in acts if a.get('action') == 'scroll_pool']
        c = days[day]
        c['matches'] += 1
        c['wins'] += win
        # K1
        for p in rs['pick']:
            pref = p.get('preferred') or []
            if not pref:
                continue
            c['picks'] += 1
            if p['picked'] == pref[0]:
                c['top1'] += 1
                continue
            ind = {x['id']: x.get('individual') or 0 for x in (p.get('candidates') or [])}
            gap = ind.get(pref[0], 0) - ind.get(p['picked'], 0)
            hhmm = D.datetime.fromtimestamp(p['at']).strftime('%H:%M:%S')
            sought = any(abs(_sec(t) - _sec(hhmm)) <= 20 and _sec(t) <= _sec(hhmm) for t in scroll_at)
            c['miss'] += 1
            c['miss_sought'] += sought
            c['miss_gap10'] += gap >= 10
            missed[pref[0]] += 1
            missed_sought[pref[0]] += sought
            gaps[day].append(gap)
        # K2
        n_in = own_pick_inputs(d, prev_end)
        c['auto'] += n_in is not None and n_in < 5
        # K3
        npick = len(rs['pick'])
        c['picks5'] += npick >= 5
        final = (rs['leader'][-1].get('final_own') if rs['leader'] else None) or []
        team = [m if isinstance(m, str) else (m or {}).get('name') for m in d['summary'].get('our_team', [])]
        # 판 기록의 우리 팀은 이름뿐 → 같은 판 픽 기록(이름·cid)으로 cid 로 바꿔 리더 기록(cid)과 비교
        name2cid = {x.get('pick'): str(x.get('cid')) for x in (d.get('draft') or {}).get('our_picks', []) if x.get('cid')}
        for x in final:
            name2cid.setdefault(nm(x, element=False), x)
        c['leader_rec'] += len(final) == 4
        c['team4'] += len(team) >= 4
        c['team_match'] += bool(final) and sorted(final) == sorted(name2cid.get(t, t) for t in team)
        opp5 = rs['ban'][-1].get('slots') if rs['ban'] else None
        opp_ids = [s.get('id') for s in (opp5 or []) if s.get('id')]
        c['opp5'] += len(set(opp_ids)) == 5
        match_rows.append({'match': mid, 'day': day, 'win': win, 'final': final, 'team': team,
                           'opp': opp_ids, 'banned': (rs['ban'][-1].get('chosen_id') if rs['ban'] else None),
                           'picks': rs['pick']})

    # ---- K4 favorites usage (final team = leader record, fallback = recorded picks)
    picked = C.Counter(); final_n = C.Counter(); final_w = C.Counter(); top1 = C.Counter()
    for m in match_rows:
        for p in m['picks']:
            picked[p['picked']] += 1
            if p.get('preferred'):
                top1[p['preferred'][0]] += 1
        for x in m['final']:
            final_n[x] += 1
            final_w[x] += m['win']
    fav_rows = []
    for cid in fav:
        fav_rows.append({'cid': cid, 'name': nm(cid), 'picked': picked[cid], 'final': final_n[cid],
                         'win': final_w[cid], 'top1': top1[cid], 'runes': cid in rune_ids})
    k4 = {'favorites': len(fav), 'never_picked': sum(r['picked'] == 0 for r in fav_rows),
          'sample_ok': sum(r['final'] >= MIN_SAMPLE for r in fav_rows),
          'runes_known': sum(r['runes'] for r in fav_rows),
          'top7_share': (sum(sorted((r['picked'] for r in fav_rows), reverse=True)[:7]) /
                         max(1, sum(r['picked'] for r in fav_rows)))}

    # ---- K5 opponent left / banned
    seen = C.Counter(); banned = C.Counter(); left = C.Counter(); left_w = C.Counter()
    for m in match_rows:
        if len(set(m['opp'])) != 5:
            continue
        for o in set(m['opp']):
            seen[o] += 1
            if o == m['banned']:
                banned[o] += 1
            else:
                left[o] += 1
                left_w[o] += m['win']
    base = sum(m['win'] for m in match_rows) / max(1, len(match_rows))
    opp_rows = sorted(({'cid': o, 'name': nm(o), 'seen': seen[o], 'banned': banned[o], 'left': left[o],
                        'left_wr': left_w[o] / left[o] if left[o] else None}
                       for o in seen if left[o] >= MIN_SAMPLE), key=lambda r: r['left_wr'])

    # ---- K6 AUC of draft score per match (sum over our 5 picks at pick time)
    comps = ('individual', 'matchup', 'meta_prior', 'data_base', 'own_record', 'reply', 'gap_fill')
    halves = {'앞(~%s 전)' % SPLIT: [], '뒤(%s~)' % SPLIT: []}
    for m in match_rows:
        if len(m['picks']) < 5:
            continue
        vec = C.Counter()
        for p in m['picks']:
            row = next((x for x in (p.get('candidates') or []) if x.get('id') == p['picked']), None)
            if row is None:
                break
            for k in comps:
                vec[k] += row.get(k) or 0
            vec['data_vs'] += sum((row.get('data_vs') or {}).values())
            vec['data_synergy'] += sum((row.get('data_synergy') or {}).values())
        else:
            key = '뒤(%s~)' % SPLIT if m['day'] >= SPLIT else '앞(~%s 전)' % SPLIT
            halves[key].append((vec, m['win']))
    k6 = {}
    for h, rows in halves.items():
        k6[h] = {'n': len(rows)}
        for k in comps + ('data_vs', 'data_synergy'):
            a = auc([v[k] for v, _ in rows], [y for _, y in rows])
            k6[h][k] = None if a is None else round(a, 3)

    return {'days': {k: dict(v) for k, v in sorted(days.items())},
            'gaps': {k: sorted(v) for k, v in gaps.items()},
            'missed': [(c, nm(c), n, missed_sought[c]) for c, n in missed.most_common(15)],
            'fav': sorted(fav_rows, key=lambda r: -r['picked']), 'k4': k4,
            'opp': opp_rows, 'base_wr': base, 'k6': k6, 'n': len(match_rows)}


def _sec(hhmmss):
    h, m, s = (int(float(x)) for x in hhmmss.split(':'))
    return h * 3600 + m * 60 + s


def pct(a, b):
    return '%5.1f%%' % (100 * a / b) if b else '   - '


def report(r):
    print('옥절 픽 KPI — %d판 (승률 %.1f%%)' % (r['n'], 100 * r['base_wr']))
    print('\n[K1 1순위 실행 · K2 자동 픽 · K3 기록 완전성] 일별')
    print('날짜        판  승률   픽  1순위실행  놓침(탐색시도/점수차≥10)  자동  픽5    리더4  팀4    팀=리더 상대5')
    tot = C.Counter()
    for day, c in r['days'].items():
        tot.update(c)
        print('%s %3d %s %4d %s   %3d (%2d/%2d)               %2d  %s %s %s %s %s' % (
            day, c['matches'], pct(c['wins'], c['matches']), c['picks'], pct(c['top1'], c['picks']),
            c['miss'], c['miss_sought'], c['miss_gap10'], c['auto'], pct(c['picks5'], c['matches']),
            pct(c['leader_rec'], c['matches']), pct(c['team4'], c['matches']),
            pct(c['team_match'], c['matches']), pct(c['opp5'], c['matches'])))
    c = tot
    print('합계       %3d %s %4d %s   %3d (%2d/%2d)               %2d  %s %s %s %s %s' % (
        c['matches'], pct(c['wins'], c['matches']), c['picks'], pct(c['top1'], c['picks']),
        c['miss'], c['miss_sought'], c['miss_gap10'], c['auto'], pct(c['picks5'], c['matches']),
        pct(c['leader_rec'], c['matches']), pct(c['team4'], c['matches']),
        pct(c['team_match'], c['matches']), pct(c['opp5'], c['matches'])))
    print('\n자주 놓친 1순위(놓친 횟수, 그중 탐색 시도):')
    print('  ' + ' · '.join('%s %d(%d)' % (n, k, s) for _, n, k, s in r['missed']))

    k4 = r['k4']
    print('\n[K4 보유 활용] favorites %d · 0픽 %d · 최종팀 %d판+ %d · 룬 데이터 %d · 상위7 픽 비중 %.0f%%' % (
        k4['favorites'], k4['never_picked'], MIN_SAMPLE, k4['sample_ok'], k4['runes_known'], 100 * k4['top7_share']))
    print('  몬스터              픽  1순위  최종팀  승률   룬')
    for f in r['fav']:
        print('  %-16s %4d %5d %6d  %s  %s' % (f['name'][:16], f['picked'], f['top1'], f['final'],
                                              pct(f['win'], f['final']), 'O' if f['runes'] else '-'))

    print('\n[K5 상대 몬스터] 남겼을 때 %d판+ (낮은 순, 전체 %.1f%%)' % (MIN_SAMPLE, 100 * r['base_wr']))
    for o in r['opp'][:12]:
        print('  %-14s 만남 %3d  밴 %2d (%s)  남김 %3d  승률 %s' % (o['name'][:14], o['seen'], o['banned'],
              pct(o['banned'], o['seen']), o['left'], pct(o['left_wr'] * o['left'], o['left'])))

    print('\n[K6 드래프트 점수(우리 5픽 합) → 승패 AUC]')
    for h, v in r['k6'].items():
        print('  %-14s n=%3d  ' % (h, v['n']) + '  '.join('%s %.3f' % (k, a) for k, a in v.items()
                                                       if k != 'n' and a is not None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--since')
    ap.add_argument('--until')
    ap.add_argument('--log', action='store_true')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    r = build(a.since, a.until)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    else:
        report(r)
    if a.log:
        c = C.Counter()
        for v in r['days'].values():
            c.update(v)
        line = {'at': D.datetime.now().strftime('%Y-%m-%d %H:%M'), 'since': a.since, 'matches': r['n'],
                'k1_top1': round(c['top1'] / max(1, c['picks']), 4), 'k2_auto': c['auto'],
                'k3_picks5': round(c['picks5'] / max(1, c['matches']), 4),
                'k3_leader4': round(c['leader_rec'] / max(1, c['matches']), 4),
                'k3_team_match': round(c['team_match'] / max(1, c['matches']), 4),
                'k3_opp5': round(c['opp5'] / max(1, c['matches']), 4), **r['k4']}
        with open(ROOT / 'data-runtime/okjeol-pick-kpi.jsonl', 'a', encoding='utf8') as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
