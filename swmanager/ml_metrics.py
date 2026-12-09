"""관리자 '학습 · 승률' 탭의 수치 모음 (설계 34 §7.10, 사용자 2026-12-02 22:30).

읽기 전용. 게임 입력·학습 실행 없음. 원천:
  data-runtime/ml/history.jsonl   학습 회차별 지표 (tools/ml/train.py)
  data-runtime/ml/bench.jsonl     고정 시험지: 관전량(학습 전투 수) 대비 정확도 (tools/ml/bench.py) — 탭의 맨 위
  data-runtime/ml/curve.jsonl     학습 곡선 (tools/ml/curve.py)
  data-runtime/ml/quality.jsonl   수집량 (tools/ml/loop.py, 없으면 docs/ml/ml-report.md 머리줄)
  data-runtime/world-arena.sqlite3 rta_matches   계정별 월드아레나 승패
  data-runtime/wa-rating.sqlite3  rating          계정별 승점
  data-reference/ml-roadmap.json  목표·개선 계획 상태·엔진 변경 시점 (코드 수정 없이 갱신)
"""
import datetime as _dt
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACCOUNTS = ('account2', 'account1', 'account3')   # 옥절(목표 계정) 먼저 — 색 순서도 이 순서로 고정
DEFAULT_TARGETS = {'skill_split': 90.0, 'skill_turn': 90.0, 'target': 60.0, 'win12': 70.0,
                   'win_draft': 60.0, 'skill_bar_battles': 1000, 'okjeol_rating': 1200}


def _jsonl(path):
    out = []
    try:
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _pct(v):
    return None if v is None else round(100.0 * float(v), 1)


def _get(d, *keys):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def run_metrics(h):
    """One training run (history.jsonl line) -> the numbers the tab plots, in percent."""
    v2 = h.get('V2') or {}
    m4 = h.get('M4') or {}
    target_vals = [m4.get('lightgbm'), m4.get('hybrid focus+model')]
    target_vals = [v for v in target_vals if isinstance(v, (int, float))]
    v4 = v2.get('M4') or {}
    v_target = [v for v in (v4.get('lightgbm'), v4.get('hybrid focus+model')) if isinstance(v, (int, float))]
    split20 = _get(v2, 'M3 split', 'monsters >= 20 turns') or {}
    if not split20.get('turns'):   # 12-02 17:41: 빨강 평가 첫 회차는 20턴 넘는 몬스터가 없어 match=0 — 측정 없음으로
        split20 = {}
    return {
        'at': h.get('run_at', ''),
        'drafts': h.get('drafts'), 'battles': h.get('battles'),
        # 스킬 분배 일치도: 스킬바 전투 5겹 교차검증, 테스트 20턴 이상 몬스터 (설계 34 §7.7)
        'skill_split': _pct(split20.get('match')),
        'skill_split_ceiling': _pct(split20.get('ceiling')),
        'skill_split_turns': split20.get('turns'),
        'skill_split_all': _pct(_get(v2, 'M3 split', 'monsters >= 1 turns', 'match')) if split20 else None,
        'v2_eval': (v2.get('battles_train_v2'), v2.get('battles_test_v2')) if v2 else None,
        # 스킬 1회 적중: 스킬바 판독 턴 (V2, 12-02 17시 이후 빨강 평가)
        'skill_turn': _pct(_get(v2, 'M3', 'skill-bar turns', 'ready-masked')),
        'skill_turn_base': _pct(_get(v2, 'M3', 'skill-bar turns', 'highest-ready')),
        'tier': h.get('V2_tier') or '',
        # 대상: 최근 30% 전체 평가(표본 큼), 모델 = LightGBM·혼합 중 높은 값, 규칙 = 집중 유지→최저 체력
        'target': _pct(max(target_vals)) if target_vals else None,
        'target_base': _pct(m4.get('baseline keep focus->lowest')),
        'target_v2': _pct(max(v_target)) if v_target else None,
        'target_v2_base': _pct(v4.get('baseline keep focus->lowest')),
        # 승자: 12턴 뒤(로지스틱) / 드래프트만(상성+1.5×시너지 부호)
        'win12': _pct(_get(h, 'M1b', 'after 12 turns', 'logistic', 'acc')),
        'win12_auc': _get(h, 'M1b', 'after 12 turns', 'logistic', 'auc'),
        'win_draft': _pct(_get(h, 'M1', 'baseline matchup+1.5syn', 'acc')),
    }


def _report_quality(root):
    """Fallback before loop.py wrote quality.jsonl: the auto report's header lines."""
    try:
        text = (root / 'docs' / 'ml' / 'ml-report.md').read_text(encoding='utf-8')[:1500]
    except OSError:
        return {}
    out = {}
    m = re.search(r'갱신 (\S+ \S+) · 드래프트 (\d+)판 · 전투 (\d+)판', text)
    if m:
        out.update(at=m.group(1), drafts=int(m.group(2)), battles=int(m.group(3)))
    m = re.search(r'전투 (\d+)판 · 전투당 턴 ([\d.]+) · 그중 스킬 아는 턴 ([\d.]+)', text)
    if m:
        out.update(v2_battles=int(m.group(1)), v2_turns_per_battle=float(m.group(2)),
                   v2_known_skill_per_battle=float(m.group(3)))
    return out


def _connect(path):
    return sqlite3.connect('file:%s?mode=ro' % Path(path).as_posix(), uri=True, timeout=2)


def match_results(runtime):
    """{account: [(ended_iso, day, won)]} oldest first; draws count as not won."""
    out = {a: [] for a in ACCOUNTS}
    path = Path(runtime) / 'world-arena.sqlite3'
    if not path.exists():
        return out
    try:
        db = _connect(path)
        try:
            for acc, day, result, ended in db.execute(
                    "select account, day, result, ended from rta_matches "
                    "where result in ('victory','defeat','draw') order by ended"):
                out.setdefault(acc, []).append((ended, day, result == 'victory'))
        finally:
            db.close()
    except sqlite3.Error:
        pass
    return out


def daily_rates(results, days=14):
    """{account: [(day, wins, games)]} for the last `days` days that have games (any account)."""
    all_days = sorted({d for rows in results.values() for _, d, _ in rows})[-days:]
    out = {}
    for acc, rows in results.items():
        per = {}
        for _, d, won in rows:
            if d in all_days:
                w, n = per.get(d, (0, 0))
                per[d] = (w + int(won), n + 1)
        out[acc] = [(d,) + per.get(d, (0, 0)) for d in all_days]
    return all_days, out


def recent_rate(rows, n=30):
    """Win rate of the last n games and of the n before that (percent, or None)."""
    last = rows[-n:]
    prev = rows[-2 * n:-n]
    rate = lambda s: round(100.0 * sum(w for _, _, w in s) / len(s), 1) if s else None
    return rate(last), rate(prev), len(last)


def ratings(runtime, days=21):
    """{account: [(day, last points of that day)]} for the last `days` days with readings."""
    out = {a: [] for a in ACCOUNTS}
    path = Path(runtime) / 'wa-rating.sqlite3'
    if not path.exists():
        return [], out
    rows = []
    try:
        db = _connect(path)
        try:
            rows = db.execute('select account, at, points from rating where points is not null order by at').fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return [], out
    per = {}
    for acc, at, pts in rows:
        day = _dt.datetime.fromtimestamp(at).strftime('%Y-%m-%d')
        per.setdefault(acc, {})[day] = int(pts)
    all_days = sorted({d for m in per.values() for d in m})[-days:]
    for acc in out:
        # 경기가 없던 날은 승점이 그대로이므로 직전 값을 이어 쓴다(첫 기록 전은 빈 값).
        m = per.get(acc, {})
        prior = [d for d in m if d < all_days[0]] if all_days else []
        last = m[max(prior)] if prior else None
        series = []
        for d in all_days:
            last = m.get(d, last)
            series.append((d, last))
        out[acc] = series
    return all_days, out


def roadmap(root):
    try:
        data = json.loads((root / 'data-reference' / 'ml-roadmap.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    targets = dict(DEFAULT_TARGETS)
    targets.update(data.get('targets') or {})
    data['targets'] = targets
    data.setdefault('plan', [])
    data.setdefault('changes', [])
    return data


# 고정 시험지 지표 (tools/ml/bench.py, 사용자 12-02 22:45 "관전을 하면 할수록 정확도가 올라가야")
BENCH_METRICS = (('skill', '스킬 1회(빨강)'), ('target', '대상'), ('win12', '승자 12턴 뒤'), ('win_draft', '승자 드래프트만'))
RISING, FALLING = 0.3, -0.3   # 관전 100판당 %p — 이 이상이면 '오름'


def slope(rows, key):
    """Least-squares change per 100 more watched battles (percent points), with first/last value and point count."""
    pts = [(float(r['train_battles']), 100.0 * r[key]) for r in rows
           if r.get(key) is not None and r.get('train_battles')]
    if len(pts) < 2:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    if var <= 0 or max(xs) - min(xs) < 50:
        return None
    b = sum((x - mx) * (y - my) for x, y in pts) / var
    return {'per100': round(100 * b, 2), 'first': round(ys[0], 1), 'last': round(ys[-1], 1), 'points': len(pts),
            'span': int(max(xs) - min(xs))}


def trend(s):
    if not s:
        return '측정 중', None
    if s['per100'] >= RISING:
        return '오름', 'up'
    if s['per100'] <= FALLING:
        return '내림', 'down'
    return '평탄', 'flat'


def bench(runtime):
    rows = _jsonl(Path(runtime) / 'ml' / 'bench.jsonl')
    if not rows:
        return None
    cur, model = rows[-1].get('bench'), rows[-1].get('model')
    # 12-02 23:44 (설계 34 §7.11): a changed model gets its own 25-100% curve; draw the latest model's rows only
    rows = sorted((r for r in rows if r.get('bench') == cur and r.get('model') == model),
                  key=lambda r: (r.get('train_battles') or 0, r.get('run_at', '')))
    last = rows[-1]
    return {'created': cur, 'model': model, 'rows': rows, 'test_all': last.get('test_all'), 'test_red': last.get('test_red'),
            'slopes': {k: slope(rows, k) for k, _ in BENCH_METRICS}}


# 2026-12-02 23:43 D1 (설계 34 §7.11): live recognition accuracy (tools/claude/recog_kpi.py, every learning cycle)
RECOG = (('R1 밴 화면 상대 5명 이름', '드래프트 상대 이름 5/5', 95.0, True),
         ('R2 전투 적 행 식별률', '전투 적 식별', 97.0, True),
         ('R2 식별했는데 출전 명단에 없음(오인식)', '적 오인식', 1.0, False),
         ('R3 첫 턴 아군 4마리 읽음', '첫 턴 아군 4마리', 98.0, True))
RECOG_NAMES = {'다에': 'account1', '옥절': 'account2', '희옥': 'account3'}


def _pct_text(v):
    try:
        return float(str(v).rstrip('%'))
    except (TypeError, ValueError):
        return None


def recognition(runtime):
    """{'at', 'rows': [(label, target, higher_is_better, {account: value})]} from the latest recog-kpi.jsonl line."""
    rows = _jsonl(Path(runtime) / 'ml' / 'recog-kpi.jsonl')
    if not rows:
        return None
    last = rows[-1]
    kpi = last.get('kpi') or {}
    out = []
    for key, label, target, higher in RECOG:
        vals = {acc: _pct_text((kpi.get(name) or {}).get(key)) for name, acc in RECOG_NAMES.items()}
        out.append((label, target, higher, vals))
    games = {acc: (kpi.get(name) or {}).get('경기 수') for name, acc in RECOG_NAMES.items()}
    return {'at': last.get('at'), 'since': last.get('since'), 'rows': out, 'games': games}


# 2026-12-03 14:4x design 34 §7.12-1 (user: "대응 승률표도 바로 켜서 관리자에도 보이게 … 어느 정도 수치로 정확해지는지 가시성"):
# the reply table the draft engine uses (data-reference/replay-response-pick.json) and one accuracy row per learning
# cycle (data-runtime/ml/response-pick.jsonl, tools/ml/response_pick.py --cycle).
def replies(root, runtime):
    try:
        data = json.loads((Path(root) / 'data-reference' / 'replay-response-pick.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        data = None
    hist = _jsonl(Path(runtime) / 'ml' / 'response-pick.jsonl')
    if not data and not hist:
        return None
    s = (data or {}).get('summary') or {}
    return {'built': (data or {}).get('built'), 'matches': (data or {}).get('matches'),
            'pairs_20': (data or {}).get('pairs_20'), 'pairs_50': (data or {}).get('pairs_50'),
            'first_reply': s.get('first_reply') or [], 'reliable': s.get('reliable_replies') or [], 'history': hist}


# Replay collectors (tools/claude/replay_study_run.py -> data-runtime/replay-study-account*.json): so a stopped
# collector (e.g. after a PC restart) shows on the tab instead of silently ending the data growth.
COLLECT_STATES = {'recording': '녹화 중', 'navigating': '이동 중', 'waiting': '대기', 'pausing': '정지 요청',
                  'stopped': '정지', 'done': '목표 도달'}


def collectors(runtime):
    out = {}
    for acc in ('account1', 'account2', 'account3'):
        try:
            d = json.loads((Path(runtime) / ('replay-study-%s.json' % acc)).read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        out[acc] = {'state': d.get('state'), 'label': COLLECT_STATES.get(d.get('state'), d.get('state') or '?'),
                    'detail': d.get('detail'), 'updated': d.get('updated'), 'recorded': d.get('recorded'),
                    'target': d.get('target'), 'started': d.get('started')}
    return out


def load(root=None, runtime=None):
    root = Path(root or ROOT)
    runtime = Path(runtime or (root / 'data-runtime'))
    ml = runtime / 'ml'
    runs = [run_metrics(h) for h in _jsonl(ml / 'history.jsonl')]
    curve = (_jsonl(ml / 'curve.jsonl') or [None])[-1]
    quality = (_jsonl(ml / 'quality.jsonl') or [None])[-1] or _report_quality(root)
    results = match_results(runtime)
    days, daily = daily_rates(results)
    recent = {a: recent_rate(rows) for a, rows in results.items()}
    rating_days, rating = ratings(runtime)
    return {
        'generated': _dt.datetime.now(),
        'runs': runs, 'curve': curve, 'quality': quality, 'bench': bench(runtime),
        'days': days, 'daily': daily, 'recent': recent,
        'rating_days': rating_days, 'rating': rating,
        'roadmap': roadmap(root),
        'recognition': recognition(runtime),
        'replies': replies(root, runtime),
        'collectors': collectors(runtime),
    }


# 2026-12-04 (설계 12, 사용자 "그래프들 최신 데이터 바로바로 반영하는 거야?"): 탭이 읽는 원본이 바뀌었는지 — 보이는 동안
# 30초마다 비교(파일 stat 약 15개 + 수집 상태 3개, 1 ms 안팎). 수집 상태는 매 분 'updated'만 바뀌므로 그 값은 뺌.
SIGNATURE_RUNTIME = ('ml/history.jsonl', 'ml/curve.jsonl', 'ml/quality.jsonl', 'ml/bench.jsonl', 'ml/recog-kpi.jsonl',
                     'ml/response-pick.jsonl', 'world-arena.sqlite3', 'world-arena.sqlite3-wal', 'wa-rating.sqlite3',
                     'wa-rating.sqlite3-wal')
SIGNATURE_ROOT = ('data-reference/ml-roadmap.json', 'data-reference/replay-response-pick.json', 'docs/ml/ml-report.md')


def signature(root=None, runtime=None):
    root = Path(root or ROOT)
    runtime = Path(runtime or (root / 'data-runtime'))
    out = []
    for p in [runtime / n for n in SIGNATURE_RUNTIME] + [root / n for n in SIGNATURE_ROOT]:
        try:
            st = p.stat()
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    for acc, d in sorted(collectors(runtime).items()):
        out.append((acc, tuple(sorted((k, str(v)) for k, v in d.items() if k != 'updated'))))
    return tuple(out)


def latest(runs, key):
    """(latest value, previous value) of a metric over runs that have it."""
    vals = [r[key] for r in runs if r.get(key) is not None]
    if not vals:
        return None, None
    return vals[-1], (vals[-2] if len(vals) > 1 else None)


def curve_series(curve):
    """Learning-curve lines (design 34 §7.9 table): skill on the red test set, the rest on the full test set."""
    if not curve:
        return [], []
    full = curve.get('all') or []
    red = curve.get('red: old data share') or []
    xs = ['%d%%' % round(100 * row[0]) for row in (red or full)]
    def pick(rows, key):
        return [None if key not in row[2] else round(100 * row[2][key], 1) for row in rows]
    lines = []
    if red:
        lines.append(("스킬(빨강)", pick(red, 'M3 skill')))
    if full:
        lines.append(('대상', pick(full, 'M4 target')))
        lines.append(("승자 12턴", pick(full, 'win after 12 turns')))
        lines.append(("승자 드래프트", pick(full, 'win draft only')))
    return xs, lines
