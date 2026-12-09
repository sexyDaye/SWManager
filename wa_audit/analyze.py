"""Aggregate 옥절 match audits -> score adjustment suggestions (design 31). 옥절 only (AGENTS.md outcome rule).

Per enemy monster over all audited matches: appearances, wins/losses with it, mean damage share vs mean start
threat share, times most lethal, mean start rank. Suggested threat_adj delta = clamp(20 x (damage - threat), +-6),
only with >= MIN_N appearances; the cumulative value stays within +-15. Also our picks (win rate, mean pick score,
times the pick was not the best candidate), bans, leaders and targeting flags.
Writes wa_audit/logs/okjeol/summary.md and suggestions.json; --apply writes threat_adj (backup + manual note).
"""
import json
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

try:
    from wa_audit.common import ROOT, OUT, write_json
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from wa_audit.common import ROOT, OUT, write_json

MIN_N = 3
K = 20.0
STEP = 6.0
CAP = 15.0
CORRECTIONS = ROOT / 'data-reference' / 'power-corrections.json'


def load_matches(since=None):
    recs = []
    for path in sorted((OUT / 'okjeol' / 'matches').glob('*/*.json')):
        try:
            r = json.loads(path.read_text(encoding='utf8'))
        except Exception:
            continue
        if since and r.get('day', '') < since:
            continue
        if r.get('summary', {}).get('result') in ('victory', 'defeat', 'draw'):
            recs.append(r)
    return recs


def aggregate(recs):
    enemy = defaultdict(lambda: {'n': 0, 'w': 0, 'l': 0, 'dmg': 0.0, 'thr': 0.0, 'thr_n': 0, 'lethal': 0, 'rank': 0, 'rank_n': 0})
    own = defaultdict(lambda: {'n': 0, 'w': 0, 'score': 0.0, 'score_n': 0, 'not_best': 0})
    bans = defaultdict(lambda: {'n': 0, 'w': 0})
    leaders = defaultdict(lambda: {'n': 0, 'w': 0})
    flags = defaultdict(int)
    names = {}
    for r in recs:
        win = r['summary']['result'] == 'victory'
        flags['matches'] += 1
        flags['wins'] += win
        for k in ('not_top_threat', 'hit_invincible', 'hit_guarded', 'target_no_drop', 'turns'):
            flags[k] += r['summary'].get(k) or 0
        flags['auto_pick_suspected'] += bool(r['draft'].get('auto_pick_suspected'))
        lethal = (r['summary'].get('lethal') or {}).get('cid')
        for e in r.get('enemies') or []:
            c = str(e['cid']); names[c] = e['name']; s = enemy[c]
            s['n'] += 1; s['w'] += win; s['l'] += (not win)
            s['dmg'] += e.get('damage_share') or 0.0
            if e.get('threat_share') is not None:
                s['thr'] += e['threat_share']; s['thr_n'] += 1
            if e.get('start_rank'):
                s['rank'] += e['start_rank']; s['rank_n'] += 1
            s['lethal'] += (c == str(lethal))
        for p in r['draft'].get('our_picks') or []:
            c = str(p.get('cid')); names[c] = p['pick']; s = own[c]
            s['n'] += 1; s['w'] += win
            if isinstance(p.get('picked_score'), (int, float)):
                s['score'] += p['picked_score']; s['score_n'] += 1
            if (isinstance(p.get('best_score'), (int, float)) and isinstance(p.get('picked_score'), (int, float))
                    and p['best_score'] - p['picked_score'] >= 5):
                s['not_best'] += 1
        b = r['draft'].get('ban') or {}
        if b.get('cid'):
            bans[str(b['cid'])]['n'] += 1; bans[str(b['cid'])]['w'] += win; names[str(b['cid'])] = b.get('banned')
        if r['draft'].get('leader'):
            leaders[r['draft']['leader']]['n'] += 1; leaders[r['draft']['leader']]['w'] += win
    return enemy, own, bans, leaders, flags, names


def current_adj():
    try:
        return json.loads(CORRECTIONS.read_text(encoding='utf8')).get('threat_adj', {})
    except Exception:
        return {}


def suggestions(enemy, names):
    adj = current_adj()
    out = []
    for c, s in enemy.items():
        if s['n'] < MIN_N or not s['thr_n']:
            continue
        dmg = s['dmg'] / s['n']; thr = s['thr'] / s['thr_n']
        delta = max(-STEP, min(STEP, K * (dmg - thr)))
        if abs(delta) < 1.0:
            continue
        cur = float((adj.get(c) or {}).get('value', 0.0))
        new = max(-CAP, min(CAP, cur + delta))
        out.append({'cid': c, 'name': names.get(c, c), 'n': s['n'], 'mean_damage': round(dmg, 3), 'mean_threat': round(thr, 3),
                    'lethal': s['lethal'], 'current': round(cur, 2), 'suggested': round(new, 2), 'delta': round(new - cur, 2)})
    return sorted(out, key=lambda x: -abs(x['delta']))


def apply(sugs, note):
    from rta_local.weights import corrections_frozen
    if corrections_frozen():
        # Design 33: corrections frozen; change them only through the offline gate (docs/design/33).
        return None
    data = json.loads(CORRECTIONS.read_text(encoding='utf8'))
    backup = CORRECTIONS.with_name(CORRECTIONS.name + '.bak-' + time.strftime('%Y%m%d-%H%M') + '-wa_audit')
    if not backup.exists():
        shutil.copy2(CORRECTIONS, backup)
    adj = data.setdefault('threat_adj', {})
    for s in sugs:
        e = adj.setdefault(s['cid'], {'value': 0.0, 'n': 0, 'name': s['name']})
        e['value'] = s['suggested']
        e['manual'] = '%s wa_audit %d판 평균 피해 %.0f%% / 위협 몫 %.0f%% → %.2f→%.2f' % (
            note, s['n'], 100 * s['mean_damage'], 100 * s['mean_threat'], s['current'], s['suggested'])
    CORRECTIONS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
    return backup


def report(since=None, do_apply=False):
    recs = load_matches(since)
    enemy, own, bans, leaders, flags, names = aggregate(recs)
    sugs = suggestions(enemy, names)
    write_json(OUT / 'okjeol' / 'suggestions.json', {'generated': time.strftime('%Y-%m-%d %H:%M'), 'since': since,
                                                       'matches': len(recs), 'threat_adj': sugs})
    n = flags['matches'] or 1
    L = ['# 옥절 월드아레나 집계 (%s, %d판%s)' % (time.strftime('%m-%d %H:%M'), len(recs), (' · ' + since + '부터') if since else ''),
         '', '- 승 %d / 패 %d (승률 %.0f%%)' % (flags['wins'], flags['matches'] - flags['wins'], 100 * flags['wins'] / n),
         '- 판당: 최고 위협 아님 %.1f턴 · 보호/반사 대상 %.1f턴 · 무적 대상 %.1f턴 · 대상 체력 안 줄어듦 %.1f턴 · 자동 픽 의심 %d판' % (
             flags['not_top_threat'] / n, flags['hit_guarded'] / n, flags['hit_invincible'] / n, flags['target_no_drop'] / n,
             flags['auto_pick_suspected']),
         '', '## 위협 보정 제안 (같은 적 %d판 이상, 피해 몫 − 위협 몫)' % MIN_N]
    for s in sugs[:20]:
        L.append('- %s: %d판 피해 %.0f%% / 위협 %.0f%% · 최다 피해 %d회 → threat_adj %.2f → %.2f' % (
            s['name'], s['n'], 100 * s['mean_damage'], 100 * s['mean_threat'], s['lethal'], s['current'], s['suggested']))
    if not sugs:
        L.append('- (조건을 채운 몬스터 없음)')
    L += ['', '## 자주 만난 적 (피해 몫 순)']
    for c, s in sorted(enemy.items(), key=lambda kv: -kv[1]['dmg'] / max(1, kv[1]['n']))[:20]:
        L.append('- %s: %d판(%d승 %d패) 평균 피해 %.0f%% · 평균 시작 순위 %.1f · 최다 피해 %d회' % (
            names.get(c, c), s['n'], s['w'], s['l'], 100 * s['dmg'] / s['n'], s['rank'] / max(1, s['rank_n']), s['lethal']))
    L += ['', '## 우리 픽']
    for c, s in sorted(own.items(), key=lambda kv: -kv[1]['n']):
        L.append('- %s: %d판 %d승(%.0f%%) · 평균 픽 점수 %.1f · 최고 후보보다 5점↑ 낮은 픽 %d회' % (
            names.get(c, c), s['n'], s['w'], 100 * s['w'] / s['n'], s['score'] / max(1, s['score_n']), s['not_best']))
    L += ['', '## 밴']
    for c, s in sorted(bans.items(), key=lambda kv: -kv[1]['n']):
        L.append('- %s: %d판 %d승' % (names.get(c, c), s['n'], s['w']))
    L += ['', '## 리더']
    for c, s in sorted(leaders.items(), key=lambda kv: -kv[1]['n']):
        L.append('- %s: %d판 %d승' % (c, s['n'], s['w']))
    if do_apply and sugs:
        backup = apply(sugs, time.strftime('%Y-%m-%d %H:%M'))
        L += ['', ('적용: %s (백업 %s)' % (len(sugs), backup.name)) if backup else
              '적용 안 함: 보정 동결(설계 33)']
    path = OUT / 'okjeol' / 'summary.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(L) + '\n', encoding='utf8')
    return path


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='옥절 World Arena aggregate + threat suggestions')
    ap.add_argument('--since', help='YYYY-MM-DD')
    ap.add_argument('--apply', action='store_true', help='write the suggested threat_adj values')
    a = ap.parse_args()
    print(report(a.since, a.apply))
