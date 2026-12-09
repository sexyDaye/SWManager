"""Design 34 §7 step 5 — one learning cycle; called by tools/claude/replay_learn.py every STEP new recordings.

1. (unless --no-analyze) analyze_replay_rec.py: recordings -> replay-actions.jsonl (deleted recordings carried over)
1b. tools/ml/replay_reread.py --apply: records read by the old popup reader (no 'reader' field) re-read from their kept
   popup image with the current rule; element fixes written to the sources and ML records, unverifiable ones excluded
   (design 34 §7.13 A3/A6, 12-03 15:5x)
2. tools/ml/extract.py --delete: ML records, verified recordings deleted
3. tools/ml/train.py (.venv-ml, GPU): M1..M5 -> data-runtime/ml/history.jsonl, data-reference/ml/*.json
3b. tools/ml/bench.py: frozen test set, accuracy vs watched battles -> data-runtime/ml/bench.jsonl (12-02 22:45)
6. tools/claude/recog_kpi.py: live recognition KPIs (last 3 days) -> data-runtime/ml/recog-kpi.jsonl (D1, 12-02 23:43)
7. tools/ml/response_pick.py --cycle: reply win-rate table data-reference/replay-response-pick.json (read by the draft
   engine by mtime) + accuracy row data-runtime/ml/response-pick.jsonl (design 34 §7.12, 12-03 14:4x)
4. tools/claude/replay_bench.py --save: live skill policy (data-reference/replay-policy.json, read by the manager by
   mtime) — only when this cycle's skill accuracy is not below the best so far
5. docs/ml/ml-report.md: metric history table, data quality (active turns per replay), pick tables by pick number,
   skill use of winners vs losers
Usage: .venv\\Scripts\\python.exe -X utf8 tools\\ml\\loop.py [--no-analyze]
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / '.venv/Scripts/python.exe')
PYML = str(ROOT / '.venv-ml/Scripts/python.exe')
RT = ROOT / 'data-runtime'
REF = ROOT / 'data-reference' / 'ml'
LOG = RT / 'ml' / 'loop.log'


def run(args, timeout=7200, low=False):
    flags = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0) if low else 0
    r = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True, encoding='utf8', errors='replace',
                       timeout=timeout, creationflags=flags)
    with open(LOG, 'a', encoding='utf8') as fh:
        fh.write('%s %s rc=%s\n%s\n%s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), ' '.join(args[1:3]), r.returncode,
                                           (r.stdout or '')[-2000:], (r.stderr or '')[-1000:]))
    return r


def history():
    p = RT / 'ml' / 'history.jsonl'
    return [json.loads(l) for l in p.read_text(encoding='utf8').splitlines() if l.strip()] if p.exists() else []


def quality():
    recs = [json.loads(p.read_text(encoding='utf8')) for p in (RT / 'ml' / 'replays').glob('*.json')]
    b = [r for r in recs if r['kind'] == 'battle']
    act = [r.get('n_active', 0) for r in b]
    v2 = [r for r in b if r.get('turns_v') == 2]
    known = [sum(1 for t in r['turns'] if not t['passive'] and t.get('slot')) for r in v2]
    return {'drafts': len(recs), 'battles': len(b),
            'active_turns_per_battle': round(sum(act) / max(1, len(act)), 1),
            'v2_battles': len(v2), 'v2_turns_per_battle': round(sum(r['n_active'] for r in v2) / max(1, len(v2)), 1),
            'v2_known_skill_per_battle': round(sum(known) / max(1, len(known)), 1)}


def report(hist, q):
    def nm_rows(rows, n=8):
        return ', '.join('%s %.0f%%(%d)' % (x['name'], 100 * x['win_shrunk'], x['games']) for x in rows[:n])
    lines = ['# 리플레이 머신러닝 보고서 (자동, tools/ml/loop.py)', '',
             '갱신 %s · 드래프트 %d판 · 전투 %d판 · 전투당 읽은 행동 턴 %.1f' % (
                 time.strftime('%Y-%m-%d %H:%M'), q['drafts'], q['battles'], q['active_turns_per_battle']),
             '스킬바 판독(v2, 설계 34 §7.5) 전투 %d판 · 전투당 턴 %.1f · 그중 스킬 아는 턴 %.1f' % (
                 q.get('v2_battles', 0), q.get('v2_turns_per_battle', 0), q.get('v2_known_skill_per_battle', 0)), '',
             '## 지표 이력 (평가 = 가장 최근 30% 리플레이)', '',
             '| 시각 | 드래프트 | 전투 | M1 승자(기준/학습) | M1b 8턴 뒤 승자 | M3 스킬(학습/기준) | M3 스킬바 턴(학습/기준, n) | M4 대상(학습/기준) |',
             '|---|---|---|---|---|---|---|---|']
    for h in hist[-30:]:
        m1, m3, m4 = h.get('M1', {}), h.get('M3', {}), h.get('M4', {})
        m1b = (h.get('M1b') or {}).get('after 8 turns') or {}
        b8 = max((m1b.get(k) or {}).get('acc', 0) if isinstance(m1b.get(k), dict) else 0 for k in ('logistic', 'lightgbm')) if m1b else 0
        sb = m3.get('skill-bar turns') or {}
        sbt = ('%.1f%% / %.1f%% (%d)' % (100 * sb['ready-masked'], 100 * sb['highest-ready'], sb['test_turns'])) if sb else '-'
        lines.append('| %s | %s | %s | %.1f%% / %.1f%% | %s | %.1f%% / %.1f%% | %s | %.1f%% / %.1f%% |' % (
            h['run_at'], h.get('drafts'), h.get('battles'),
            100 * m1.get('baseline matchup+1.5syn', {}).get('acc', 0), 100 * m1.get('torch embedding', {}).get('acc', 0),
            ('%.1f%%' % (100 * b8)) if b8 else '-',
            100 * m3.get('lightgbm (raw)', 0), 100 * m3.get('baseline highest-ready', 0), sbt,
            100 * m4.get('lightgbm', 0), 100 * m4.get('baseline keep focus->lowest', 0)))
    v2rows = [h for h in hist if h.get('V2')]
    if v2rows:
        lines += ['', '## 스킬바 판독 전투만 평가 (설계 34 §7.6 — 목표 지표: 스킬 90%, 승자 70%)', '',
                  '학습 = 이전 전투 전부 + 스킬바 전투 앞 70%, 평가 = 스킬바 전투 최근 30% '
                  '(빨1~3 스킬바 전투가 20판 넘으면 그 전투만 평가 — 행 끝 "빨").', '',
                  '| 시각 | 스킬바 전투(학습/평가) | 스킬(학습 / 가장 높은 준비 스킬) | 대상(학습 / 집중→최저체력) | 승자 4·8·12턴 뒤 |',
                  '|---|---|---|---|---|']
        for h in v2rows[-20:]:
            v = h['V2']; m3 = v.get('M3', {}); m4 = v.get('M4', {}); mb = v.get('M1b', {})
            best = lambda k: max(((mb.get(k) or {}).get(m) or {}).get('acc', 0) for m in ('logistic', 'lightgbm')) if mb.get(k) else 0
            lines.append('| %s | %d/%d%s | %.1f%% / %.1f%% (%d턴) | %.1f%% / %.1f%% (%d턴) | %.0f%% · %.0f%% · %.0f%% |' % (
                h['run_at'], v['battles_train_v2'], v['battles_test_v2'], ' 빨' if h.get('V2_tier') == 'red' else '',
                100 * m3.get('lightgbm (ready-masked)', 0), 100 * m3.get('baseline highest-ready', 0), m3.get('test_turns', 0),
                100 * max(m4.get('lightgbm', 0), m4.get('hybrid focus+model', 0)), 100 * m4.get('baseline keep focus->lowest', 0),
                m4.get('test_turns', 0),
                100 * best('after 4 turns'), 100 * best('after 8 turns'), 100 * best('after 12 turns')))
    sp = [h for h in hist if (h.get('V2') or {}).get('M3 split')]
    if sp:
        lines += ['', '## 스킬 분배 일치도 (사용자 12-02: 스킬 예측은 % 분배로 — 목표 90%)', '',
                  '몬스터별 스킬 사용 비율을 예측해 실제 비율과 비교(1 − 총변동거리, 턴 가중). 스킬바 전투 5겹 교차검증. '
                  '"한계" = 정답 비율을 그대로 맞혀도 표본 수 때문에 나오는 값.', '',
                  '| 시각 | 전투 | 전체 (일치/한계) | 테스트 10턴+ 몬스터 | 20턴+ 몬스터 |', '|---|---|---|---|---|']
        for h in sp[-20:]:
            m = h['V2']['M3 split']
            cell = lambda k: '%.1f%% / %.1f%% (%d턴)' % (100 * m[k]['match'], 100 * m[k]['ceiling'], m[k]['turns'])
            lines.append('| %s | %d | %s | %s | %s |' % (h['run_at'], m['battles'], cell('monsters >= 1 turns'),
                                                       cell('monsters >= 10 turns'), cell('monsters >= 20 turns')))
    try:
        t = json.loads((REF / 'pick-tables.json').read_text(encoding='utf8'))
        lines += ['', '## 픽 순서별 승률 높은 몬스터 (상위권 리플레이, 8판 이상, 20판 사전확률로 축소)', '',
                  '선픽 측 승률 %.1f%% (%d판).' % (100 * t['first_picker_win'], t['games']), '']
        names = {'1': '선픽 1픽', '2-3': '후픽 2·3픽', '4-5': '선픽 4·5픽', '6-7': '후픽 6·7픽', '8-9': '선픽 8·9픽',
                 '10': '후픽 10픽(마지막)'}
        for g in ('1', '2-3', '4-5', '6-7', '8-9', '10'):
            rows = [x for x in t['by_pick'].get(g, []) if x['games'] >= 20]
            lines.append('- **%s**: %s' % (names[g], nm_rows(rows)))
    except (OSError, ValueError, KeyError):
        pass
    try:
        su = json.loads((REF / 'skill-use.json').read_text(encoding='utf8'))
        lines += ['', '## 스킬 사용 비율: 이긴 쪽 vs 진 쪽 (몬스터별, 행동 턴 기준)', '',
                  '| 몬스터 | 턴(승/패) | 1스킬 승/패 | 2스킬 승/패 | 3스킬 승/패 |', '|---|---|---|---|---|']
        for x in su[:40]:
            cell = lambda s: '%.0f%% / %.0f%%' % (100 * x.get('s%s_win' % s, 0), 100 * x.get('s%s_lose' % s, 0))
            lines.append('| %s | %d/%d | %s | %s | %s |' % (x['name'], x['turns_win'], x['turns_lose'], cell(1), cell(2), cell(3)))
    except (OSError, ValueError):
        pass
    out = ROOT / 'docs' / 'ml' / 'ml-report.md'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(lines) + '\n', encoding='utf8')


def main():
    (RT / 'ml').mkdir(parents=True, exist_ok=True)
    before = history()
    best_skill = max((h.get('M3', {}).get('lightgbm (raw)', 0) for h in before), default=0)
    if '--no-analyze' not in sys.argv:
        run([PY, '-X', 'utf8', str(ROOT / 'tools/claude/analyze_replay_rec.py')])
    # 2026-12-03 15:5x (user: "데이터 분석이나 처리가 이상하면 절대 안 돼"): fix element misreads before extracting
    run([PY, '-X', 'utf8', str(ROOT / 'tools/ml/replay_reread.py'), '--apply'], timeout=5400, low=True)
    run([PY, '-X', 'utf8', str(ROOT / 'tools/ml/extract.py'), '--delete'])
    run([PYML, '-X', 'utf8', str(ROOT / 'tools/ml/train.py')])
    # 2026-12-02 22:45 user: '관전을 하면 할수록 정확도가 올라가야' — same frozen test set every cycle
    # (tools/ml/bench.py -> data-runtime/ml/bench.jsonl), at below-normal priority so live turns are not starved.
    run([PYML, '-X', 'utf8', str(ROOT / 'tools/ml/bench.py')], low=True)
    after = history()
    cur = after[-1] if len(after) > len(before) else None
    if cur:
        cur_skill = cur.get('M3', {}).get('lightgbm (raw)', 0)
        if cur_skill >= best_skill - .005:
            run([PY, '-X', 'utf8', str(ROOT / 'tools/claude/replay_bench.py'), '--save'])
    q = quality()
    report(after, q)
    # 2026-12-02 design 34 §7.10: data volume per cycle for the manager's '학습 · 승률' tab (swmanager/ml_metrics.py).
    try:
        with open(RT / 'ml' / 'quality.jsonl', 'a', encoding='utf8') as fh:
            fh.write(json.dumps(dict(q, at=time.strftime('%Y-%m-%d %H:%M:%S')), ensure_ascii=False) + '\n')
    except OSError:
        pass
    # 2026-12-02 23:43 D1 (설계 34 §7.11): live recognition KPIs of the last 3 days (all accounts, read-only) for the tab
    try:
        since = time.strftime('%Y-%m-%d', time.localtime(time.time() - 3 * 86400))
        out = RT / 'ml' / 'recog-kpi-latest.json'
        run([PY, '-X', 'utf8', str(ROOT / 'tools/claude/recog_kpi.py'), '--since', since, '--json', str(out)], timeout=600, low=True)
        kpi = json.loads(out.read_text(encoding='utf8'))
        with open(RT / 'ml' / 'recog-kpi.jsonl', 'a', encoding='utf8') as fh:
            fh.write(json.dumps({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'since': since, 'kpi': kpi}, ensure_ascii=False) + '\n')
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    # 2026-12-03 14:4x (user: "대응 승률표도 바로 켜서 관리자에도 보이게 … 어느 정도 수치로 정확해지는지 가시성"):
    # rebuild the reply table from all replays and log how well it separates winners (design 34 §7.12-1)
    try:
        run([PY, '-X', 'utf8', str(ROOT / 'tools/ml/response_pick.py'), '--cycle'], timeout=900, low=True)
    except (OSError, subprocess.SubprocessError):
        pass
    print(time.strftime('%H:%M:%S'), 'ml cycle done', q, flush=True)


if __name__ == '__main__':
    main()
