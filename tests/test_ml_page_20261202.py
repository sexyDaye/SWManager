"""관리자 '학습 · 승률' 탭 (설계 34 §7.10, 2026-12-02). 임시 폴더만 사용 — 실제 data-runtime은 읽지도 쓰지 않는다."""
import json
import sqlite3
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

from swmanager import ml_metrics


def history_line(at, split_turns=500, split=0.9, tier='red'):
    return {'run_at': at, 'drafts': 2500, 'battles': 1360, 'V2_tier': tier,
            'M1': {'baseline matchup+1.5syn': {'acc': 0.555, 'auc': 0.58}},
            'M1b': {'after 12 turns': {'logistic': {'acc': 0.608, 'auc': 0.69}}},
            'M3': {'lightgbm (raw)': 0.66},
            'M4': {'lightgbm': 0.518, 'hybrid focus+model': 0.523, 'baseline keep focus->lowest': 0.498},
            'V2': {'battles_train_v2': 79, 'battles_test_v2': 35,
                   'M3': {'skill-bar turns': {'ready-masked': 0.722, 'highest-ready': 0.666}},
                   'M4': {'lightgbm': 0.489, 'hybrid focus+model': 0.485, 'baseline keep focus->lowest': 0.492},
                   'M3 split': {'monsters >= 1 turns': {'match': 0.855, 'ceiling': 0.898, 'turns': 1922},
                                'monsters >= 20 turns': {'match': split, 'ceiling': 0.927, 'turns': split_turns}}}}


def make_runtime(base):
    rt = base / 'data-runtime'
    (rt / 'ml').mkdir(parents=True)
    with open(rt / 'ml' / 'history.jsonl', 'w', encoding='utf-8') as fh:
        fh.write(json.dumps(history_line('2026-12-02 17:41:13', split_turns=0, split=0)) + '\n')
        fh.write(json.dumps(history_line('2026-12-02 20:51:40')) + '\n')
    curve = {'run_at': '2026-12-02 21:30:43',
             'all': [[f, 100, {'M4 target': .48 + f / 20, 'win after 12 turns': .6, 'win draft only': .55}] for f in (.25, .5, .75, 1.0)],
             'red: old data share': [[f, 100, {'M3 skill': .66 + f / 20}] for f in (.25, .5, .75, 1.0)]}
    (rt / 'ml' / 'curve.jsonl').write_text(json.dumps(curve) + '\n', encoding='utf-8')
    (rt / 'ml' / 'quality.jsonl').write_text(json.dumps({'drafts': 2504, 'battles': 1360, 'v2_battles': 326,
                                                        'v2_turns_per_battle': 25.4, 'v2_known_skill_per_battle': 19.3}) + '\n',
                                             encoding='utf-8')
    bench = [dict(run_at='2026-12-02 22:50:00', kind=k, train_battles=n, train_red_v2=n // 10, test_all=409, test_red=35,
                  bench='2026-12-02 22:49:00', skill=sk, target=tg, win12=.608, win_draft=.556)
             for k, n, sk, tg in [('seed 25%', 238, .665, .484), ('seed 50%', 476, .685, .494),
                                  ('seed 75%', 714, .681, .508), ('cycle', 952, .712, .518)]]
    bench.insert(0, dict(bench='old', kind='cycle', train_battles=10, skill=.1))   # 이전 시험지 줄은 무시
    for b in bench[1:]:
        b['model'] = 'c2'
    # 같은 시험지의 이전 모델 줄도 무시(12-02 23:55 모델 표시)
    bench.insert(1, dict(bench='2026-12-02 22:49:00', kind='cycle', train_battles=5000, skill=.99))
    (rt / 'ml' / 'bench.jsonl').write_text(''.join(json.dumps(b) + '\n' for b in bench), encoding='utf-8')
    kpi = {name: {'R1 밴 화면 상대 5명 이름': '78.3%', 'R2 전투 적 행 식별률': '97.5%',
                  'R2 식별했는데 출전 명단에 없음(오인식)': '%s%%' % mis, 'R3 첫 턴 아군 4마리 읽음': '-', '경기 수': 10}
           for name, mis in (('다에', 5.2), ('옥절', 0.8), ('희옥', 1.6))}
    (rt / 'ml' / 'recog-kpi.jsonl').write_text(json.dumps({'at': '2026-12-02 23:59:00', 'since': '2026-11-29', 'kpi': kpi},
                                                          ensure_ascii=False) + '\n', encoding='utf-8')
    db = sqlite3.connect(rt / 'world-arena.sqlite3')
    db.execute('create table rta_matches (id text primary key, account text, day text, result text, before_wings int, '
               'after_wings int, source text, ended text)')
    k = 0
    for day, acc, wins, games in [('2026-12-01', 'account2', 17, 30), ('2026-12-02', 'account2', 11, 30),
                                  ('2026-12-02', 'account1', 14, 30)]:
        for i in range(games):
            k += 1
            db.execute('insert into rta_matches values (?,?,?,?,1,0,?,?)',
                       ('m%d' % k, acc, day, 'victory' if i < wins else 'defeat', 'verified_result',
                        '%sT%02d:%02d:00+00:00' % (day, i // 60, i % 60)))
    db.commit(); db.close()
    db = sqlite3.connect(rt / 'wa-rating.sqlite3')
    db.execute('create table rating (match_id text primary key, account text, at real, points integer, rank integer, frame text, read_at real)')
    t0 = time.mktime((2026, 11, 30, 12, 0, 0, 0, 0, -1))
    db.execute("insert into rating values ('a', 'account2', ?, 969, 1, '', 0)", (t0,))
    db.execute("insert into rating values ('b', 'account1', ?, 919, 1, '', 0)", (t0,))
    db.execute("insert into rating values ('c', 'account2', ?, 1019, 1, '', 0)", (t0 + 86400,))
    db.execute("insert into rating values ('d', 'account2', ?, 938, 1, '', 0)", (t0 + 2 * 86400,))
    db.execute("insert into rating values ('e', 'account1', ?, null, 1, '', 0)", (t0 + 2 * 86400,))
    db.commit(); db.close()
    return rt


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.rt = make_runtime(self.base)

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_metrics_and_zero_turn_split(self):
        data = ml_metrics.load(root=self.base, runtime=self.rt)
        first, last = data['runs']
        self.assertIsNone(first['skill_split'])          # 20턴 몬스터 0 → 0%로 그리지 않음
        self.assertEqual(last['skill_split'], 90.0)
        self.assertEqual(last['skill_turn'], 72.2)
        self.assertEqual(last['target'], 52.3)          # LightGBM·혼합 중 높은 값
        self.assertEqual(last['win12'], 60.8)
        self.assertEqual(ml_metrics.latest(data['runs'], 'skill_split'), (90.0, None))

    def test_live_rates_and_rating_carry_forward(self):
        data = ml_metrics.load(root=self.base, runtime=self.rt)
        self.assertEqual(data['days'], ['2026-12-01', '2026-12-02'])
        self.assertEqual(data['daily']['account2'], [('2026-12-01', 17, 30), ('2026-12-02', 11, 30)])
        self.assertEqual(data['daily']['account1'], [('2026-12-01', 0, 0), ('2026-12-02', 14, 30)])
        rate, prev, n = data['recent']['account2']
        self.assertEqual((rate, prev, n), (36.7, 56.7, 30))
        self.assertEqual([p for _, p in data['rating']['account2']], [969, 1019, 938])
        self.assertEqual([p for _, p in data['rating']['account1']], [919, 919, 919])   # 경기 없는 날은 직전 값
        self.assertEqual([p for _, p in data['rating']['account3']], [None, None, None])

    def test_curve_and_roadmap_defaults(self):
        data = ml_metrics.load(root=self.base, runtime=self.rt)
        xs, lines = ml_metrics.curve_series(data['curve'])
        self.assertEqual(xs, ['25%', '50%', '75%', '100%'])
        self.assertEqual([n for n, _ in lines], ['스킬(빨강)', '대상', '승자 12턴', '승자 드래프트'])
        self.assertEqual(data['roadmap']['targets']['skill_split'], 90.0)   # 파일 없으면 기본 목표
        self.assertEqual(data['quality']['v2_battles'], 326)

    def test_frozen_bench_slopes(self):
        b = ml_metrics.load(root=self.base, runtime=self.rt)['bench']
        self.assertEqual(len(b['rows']), 4)                       # 현재 시험지·현재 모델 줄만
        self.assertEqual(b['model'], 'c2')
        self.assertEqual((b['test_all'], b['test_red']), (409, 35))
        sk, win = b['slopes']['skill'], b['slopes']['win12']
        self.assertAlmostEqual(sk['per100'], 0.61, places=1)       # 66.5 → 71.2 over 714 battles
        self.assertEqual(ml_metrics.trend(sk), ('오름', 'up'))
        self.assertEqual(ml_metrics.trend(win), ('평탄', 'flat'))
        self.assertEqual(ml_metrics.trend(None), ('측정 중', None))
        self.assertIsNone(ml_metrics.slope([{'train_battles': 100, 'skill': .5}], 'skill'))

    def test_recognition_kpis(self):
        rec = ml_metrics.load(root=self.base, runtime=self.rt)['recognition']
        rows = {label: (target, higher, vals) for label, target, higher, vals in rec['rows']}
        self.assertEqual(rows['드래프트 상대 이름 5/5'][2]['account1'], 78.3)
        self.assertEqual(rows['적 오인식'][:2], (1.0, False))                   # 낮을수록 좋음
        self.assertEqual(rows['적 오인식'][2]['account2'], 0.8)
        self.assertIsNone(rows['첫 턴 아군 4마리'][2]['account3'])               # '-'는 값 없음
        self.assertEqual(rec['games']['account2'], 10)

    def test_empty_runtime_does_not_fail(self):
        empty = self.base / 'empty'
        empty.mkdir()
        data = ml_metrics.load(root=empty, runtime=empty)
        self.assertEqual(data['runs'], [])
        self.assertEqual(data['days'], [])
        self.assertEqual(ml_metrics.curve_series(data['curve']), ([], []))
        self.assertIsNone(data['bench'])
        self.assertIsNone(data['recognition'])

    def test_real_roadmap_file_is_valid(self):
        rm = ml_metrics.roadmap(ml_metrics.ROOT)
        self.assertTrue(rm['plan'])
        for item in rm['plan']:
            self.assertIn(item['status'], ('todo', 'doing', 'done', 'hold'))
        for c in rm['changes']:
            time.strptime(c['at'], '%Y-%m-%d %H:%M')


class PageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.rt = make_runtime(self.base)
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('no display: %s' % exc)
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()
        self.tmp.cleanup()

    def test_page_builds_and_renders(self):
        from swmanager.dashboard import Dashboard
        from swmanager.ml_page import MlPage, LineChart

        class Ui:
            label = Dashboard.label
            button = Dashboard.button
            lighten = staticmethod(Dashboard.lighten)
        ui = Ui()
        ui.root = self.root
        ui.manager = type('M', (), {'cfg': {'data_dir': str(self.rt)}})()
        ui.account_name = lambda a: {'account1': '다에', 'account2': '옥절', 'account3': '희옥'}[a]
        frame = tk.Frame(self.root)
        frame.pack(fill='both', expand=True)
        page = MlPage(ui, frame)
        self.assertEqual(page.runtime, self.rt)
        self.root.geometry('1000x800')
        page.render(ml_metrics.load(root=self.base, runtime=self.rt))
        self.root.update()
        self.assertIn('스킬바 판독 전투 326', page.note.cget('text'))
        self.assertEqual(len(page.tiles.winfo_children()), 6)
        self.assertEqual(len(page.plan.winfo_children()), 1)
        # 학습 지표: 0턴 회차는 빠지고 측정된 회차만
        self.assertEqual(page.m_split.xs, ['20:51'])
        self.assertEqual(page.win_chart.xs, ['12.01', '12.02'])
        # 맨 위: 관전량(학습 전투 수) 대비 정확도, 숫자 가로축
        self.assertEqual(page.hero_chart.xnum, [238, 476, 714, 952])
        self.assertEqual([s['name'] for s in page.hero_chart.series], ['스킬 1회(빨강)', '대상', '승자 12턴 뒤', '승자 드래프트만'])
        self.assertEqual(len(page.hero_chips.winfo_children()), 4)
        # 실전 인식 정확도 카드: 머리줄 + 4개 항목 × 3계정
        card = page.recog.winfo_children()[0]
        texts = [w.cget('text') for w in card.winfo_children() if isinstance(w, tk.Label)]
        self.assertIn('적 오인식 (≤ 1%)', texts)
        self.assertIn('옥절 · 10판', texts)
        page.hero_chart.event_generate('<Motion>', x=300, y=120)
        # 빈 값·빈 데이터·마우스 오버가 예외 없이 그려짐
        c = LineChart(frame)
        c.pack(fill='x')
        self.root.update()
        c.set_data(['a', 'b', 'c'], [{'name': 'x', 'color': '#338ced', 'values': [1, None, 3]}],
                   markers=[{'index': 1, 'detail': ['변경']}])
        c.event_generate('<Motion>', x=200, y=100)
        c.set_data([], [])
        self.root.update()


if __name__ == '__main__':
    unittest.main()
