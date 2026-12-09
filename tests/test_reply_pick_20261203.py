"""설계 34 §7.12-1 (사용자 2026-12-03 14:4x "대응 승률표도 바로 켜서 관리자에도 보이게, 수집 지속, 정확해지는지 가시성").

1. 드래프트 엔진: 상대가 보여 준 픽 e 뒤에 고른 m의 리플레이 승률 → 판수만큼 축소·±10%p 상한·가중치 2.8, 세 계정 공통.
2. 표가 학습 회차에 다시 만들어지면 캐시된 순위가 버려진다.
3. 학습 회차(loop.py)가 표·정확도 줄을 만든다(낮은 우선순위).
4. 관리자 탭: 대응 승률표·정확도 추이·수집 상태.
임시 폴더만 사용 — 실제 data-runtime·data-reference 파일은 쓰지 않는다(실제 표는 읽기만).
"""
import importlib.util
import json
import os
import tempfile
import time
import tkinter as tk
import types
import unittest
from pathlib import Path

from rta_local.policy import DraftPolicy
from swmanager import ml_metrics
from swmanager.skill_catalog import SkillPlanner

ROOT = Path(__file__).resolve().parents[1]
ACCOUNTS = ('account1', 'account2', 'account3')
SEARA, STARK, OCEANUS, CRAIG, SON, VANESSA, OLIVER = '15713', '35913', '19712', '24714', '16813', '13812', '25313'


class ReplyEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'replay-response-pick.json'
        self.p = DraftPolicy(self.planner)
        self.p.REPLY_PATH = self.path

    def tearDown(self):
        DraftPolicy._reply.update(mtime=None, path=None, rows={})
        self.tmp.cleanup()

    def write(self, reply, bump=0):
        self.path.write_text(json.dumps({'reply': reply}), encoding='utf-8')
        if bump:
            t = time.time() + bump
            os.utime(self.path, (t, t))

    def test_reply_value_shrinks_by_games_and_caps(self):
        self.write({SEARA: {STARK: [51, 33], SON: [38, 17], CRAIG: [12, 9]}})
        self.assertAlmostEqual(self.p.reply_value(STARK, [SEARA]), 28.0)                 # 0.106 -> cap 0.10 x 280
        self.assertAlmostEqual(self.p.reply_value(SON, [SEARA]), 280 * (17 - 19) / 58)   # -9.66
        self.assertAlmostEqual(self.p.reply_value(CRAIG, [SEARA]), 280 * 3 / 32)         # 12 games: 0.094, not 0.25
        self.assertEqual(self.p.reply_value(OLIVER, [SEARA]), 0.0)                       # no replay pair
        self.assertEqual(self.p.reply_value(STARK, []), 0.0)                             # nothing visible yet
        self.assertEqual(self.p.reply_pairs(STARK, [SEARA, OLIVER]), {SEARA: (51, 33)})

    def test_missing_table_changes_nothing(self):
        self.assertEqual(self.p.reply_table(), {})
        self.assertEqual(self.p.reply_value(STARK, [SEARA]), 0.0)

    def test_reply_raises_the_answer_for_every_account(self):
        cands = [STARK, OCEANUS, CRAIG, SON, VANESSA, OLIVER]
        for account in ACCOUNTS:
            self.write({})
            base = self.p.pick_order(cands, [], account=account, opponents=[SEARA])
            low = base[-1]
            self.write({SEARA: {low: [200, 150]}}, bump=5)                                # strong, well-sampled reply
            ranked = self.p.pick_order(cands, [], account=account, opponents=[SEARA])
            self.assertLess(ranked.index(low), base.index(low), account)
            row = next(r for r in self.p.explain([low], [], account, [SEARA]) if r['id'] == low)
            self.assertAlmostEqual(row['reply'], 28.0)
            self.assertEqual(row['reply_games'], {SEARA: [200, 150]})
            DraftPolicy._reply.update(mtime=None)

    def test_rebuilt_table_clears_cached_rankings(self):
        cands = [STARK, OCEANUS, CRAIG, SON, VANESSA]
        self.write({})
        first = self.p.pick_order(cands, [], account='account2', opponents=[OLIVER])
        target = first[-1]
        self.write({OLIVER: {target: [300, 240]}}, bump=10)                               # learning cycle rewrites
        again = self.p.pick_order(cands, [], account='account2', opponents=[OLIVER])
        self.assertLess(again.index(target), first.index(target))

    def test_opener_has_no_reply_term(self):
        self.write({SEARA: {STARK: [300, 240]}})
        cands = [STARK, OCEANUS, CRAIG, SON]
        with_table = self.p.pick_order(cands, [], account='account2', opponents=[])
        self.write({}, bump=10)
        self.assertEqual(self.p.pick_order(cands, [], account='account2', opponents=[]), with_table)

    def test_real_table_is_valid(self):
        real = ROOT / 'data-reference/replay-response-pick.json'
        if not real.exists():
            self.skipTest('table not built yet')
        data = json.loads(real.read_text(encoding='utf-8'))
        self.assertGreater(data['matches'], 1000)
        self.assertTrue(data['summary']['first_reply'])
        for e, row in list(data['reply'].items())[:20]:
            for m, (n, w) in row.items():
                self.assertLessEqual(w, n)
                self.assertGreaterEqual(n, 3)


class Summary(unittest.TestCase):
    def test_columns_split_at_fifty_percent(self):
        spec = importlib.util.spec_from_file_location('response_pick_test', ROOT / 'tools/ml/response_pick.py')
        rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
        ms = []
        for b, n, w in ((STARK, 20, 15), (OCEANUS, 20, 13), (CRAIG, 20, 12), (SON, 20, 7), (OLIVER, 12, 7), (VANESSA, 20, 4)):
            for i in range(n):
                ms.append({'first': [{'pick_no': 1, 'cid': SEARA}], 'second': [{'pick_no': 2, 'cid': b}],
                           'first_won': i >= w})                      # the replying side wins w of n
        T = types.SimpleNamespace(re={}, re_w={})
        row = rp.summary(ms, T, min_games=12)['first_reply'][0]
        self.assertEqual([x['cid'] for x in row['best']], [STARK, OCEANUS])
        self.assertEqual([x['cid'] for x in row['worst']], [VANESSA, SON])
        self.assertTrue(all(2 * x['wins'] > x['games'] for x in row['best']))
        self.assertTrue(all(2 * x['wins'] < x['games'] for x in row['worst']))


class BanOptions(unittest.TestCase):
    """12-03 16:1x 설계 34 §7.13 A5: 밴 표시가 팀당 1이 아니면(11-29 팝업 전용 수집 244판) 가능한 밴 모두의 평균"""

    @classmethod
    def setUpClass(cls):
        global rp
        spec = importlib.util.spec_from_file_location('response_pick_ban', ROOT / 'tools/ml/response_pick.py')
        rp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rp)

    def team(self, flags):
        return [{'cid': str(i), 'banned': f} for i, f in enumerate(flags)]

    def test_options(self):
        self.assertEqual(rp.ban_options(self.team([0, 1, 0, 0, 0])), [['0', '2', '3', '4']])
        self.assertEqual(len(rp.ban_options(self.team([0, 0, 0, 0, 0]))), 5)
        self.assertEqual(rp.ban_options(self.team([1, 0, 1, 0, 0])), [['1', '2', '3', '4'], ['0', '1', '3', '4']])

    def test_data_pick_averages(self):
        class S:
            def pick_delta(self, x, own, opp):
                return float(x) + 0 * len(own) + 0 * len(opp)
        one = self.team([0, 0, 0, 0, 1])                 # 0+1+2+3 = 6
        none = self.team([0, 0, 0, 0, 0])                # 평균(10 - i) = 8
        self.assertEqual(rp.data_pick(S(), one, one), 6.0)
        self.assertEqual(rp.data_pick(S(), none, one), 8.0)


class LoopStep(unittest.TestCase):
    def test_cycle_builds_reply_table_at_low_priority(self):
        spec = importlib.util.spec_from_file_location('mlloop_test', ROOT / 'tools/ml/loop.py')
        loop = importlib.util.module_from_spec(spec); spec.loader.exec_module(loop)
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        rt = Path(tmp.name); (rt / 'ml').mkdir()
        calls = []

        def run(args, timeout=7200, low=False):
            calls.append((Path(args[3]).name, args[4:], low))
            if Path(args[3]).name == 'recog_kpi.py':
                Path(args[args.index('--json') + 1]).write_text('{}', encoding='utf8')
            return types.SimpleNamespace(returncode=0, stdout='', stderr='')
        loop.RT, loop.run = rt, run
        loop.history, loop.quality, loop.report = (lambda: []), (lambda: {}), (lambda a, q: None)
        import sys
        argv = sys.argv; sys.argv = ['loop.py', '--no-analyze']
        try:
            loop.main()
        finally:
            sys.argv = argv
        self.assertIn(('response_pick.py', ['--cycle'], True), calls)
        self.assertEqual(calls[-1][0], 'response_pick.py')          # after bench and recognition


def write_reply_fixture(root, runtime):
    (root / 'data-reference').mkdir(parents=True, exist_ok=True)
    summary = {'first_reply': [{'cid': SEARA, 'name': '세아라', 'games': 310, 'first_wins': 157,
                                'best': [{'cid': STARK, 'name': '슈타르크', 'games': 51, 'wins': 33},
                                         {'cid': OCEANUS, 'name': '오케아노스', 'games': 24, 'wins': 16},
                                         {'cid': CRAIG, 'name': '크레이그', 'games': 20, 'wins': 12}],     # 3rd: not shown
                                'worst': [{'cid': SON, 'name': '손행자', 'games': 38, 'wins': 17},
                                          {'cid': VANESSA, 'name': '우사', 'games': 12, 'wins': 7}]}],    # 58%: not "low"
               'reliable_replies': [{'vs': '해강', 'pick': '일레느', 'games': 35, 'wins': 26}]}
    (root / 'data-reference' / 'replay-response-pick.json').write_text(json.dumps(
        {'built': '2026-12-03 14:34', 'matches': 2688, 'pairs_20': 387, 'pairs_50': 53, 'reply': {}, 'summary': summary},
        ensure_ascii=False), encoding='utf-8')
    rows = [{'at': '2026-11-29 16:06:00', 'matches': 500, 'pairs_20': 3, 'pairs_50': 0, 'auc_data': .5961,
             'auc_reply': .5921, 'backfill': True},
            {'at': '2026-12-03 14:34:28', 'matches': 2688, 'pairs_20': 387, 'pairs_50': 53, 'auc_data': .5787,
             'auc_reply': .589, 'check': {'pick_ok': 58, 'pick_order_bad': 0, 'pick_unknown': 5,
                                          'reread_fixed_slots': 123, 'excluded': 45}}]
    (runtime / 'ml').mkdir(parents=True, exist_ok=True)
    (runtime / 'ml' / 'response-pick.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
    for acc, state, rec in (('account1', 'recording', 52), ('account2', 'waiting', 51), ('account3', 'stopped', 33)):
        (runtime / ('replay-study-%s.json' % acc)).write_text(json.dumps(
            {'account': acc, 'state': state, 'detail': '', 'updated': '2026-12-03 14:38:10', 'recorded': rec,
             'target': 1000}), encoding='utf-8')


class ReplyTab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.rt = self.base / 'data-runtime'
        write_reply_fixture(self.base, self.rt)

    def tearDown(self):
        self.tmp.cleanup()

    def test_metrics(self):
        data = ml_metrics.load(root=self.base, runtime=self.rt)
        rp, col = data['replies'], data['collectors']
        self.assertEqual((rp['matches'], rp['pairs_20'], len(rp['history'])), (2688, 387, 2))
        self.assertEqual(rp['first_reply'][0]['best'][0]['name'], '슈타르크')
        self.assertEqual({a: c['label'] for a, c in col.items()},
                         {'account1': '녹화 중', 'account2': '대기', 'account3': '정지'})

    def test_empty(self):
        empty = self.base / 'empty'; empty.mkdir()
        data = ml_metrics.load(root=empty, runtime=empty)
        self.assertIsNone(data['replies'])
        self.assertEqual(data['collectors'], {})

    def test_page_renders_reply_and_collection(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('no display: %s' % exc)
        root.withdraw()
        self.addCleanup(root.destroy)
        from swmanager.dashboard import Dashboard
        from swmanager.ml_page import MlPage

        class Ui:
            label = Dashboard.label
            button = Dashboard.button
            lighten = staticmethod(Dashboard.lighten)
        ui = Ui(); ui.root = root
        ui.manager = type('M', (), {'cfg': {'data_dir': str(self.rt)}})()
        ui.account_name = lambda a: {'account1': '다에', 'account2': '옥절', 'account3': '희옥'}[a]
        frame = tk.Frame(root); frame.pack(fill='both', expand=True)
        page = MlPage(ui, frame)
        root.geometry('1000x800')
        page.render(ml_metrics.load(root=self.base, runtime=self.rt))
        root.update()
        self.assertEqual([s['name'] for s in page.reply_auc.series], ['외부 통계만', '+ 대응표'])
        self.assertEqual(page.reply_auc.series[1]['values'], [59.2, 58.9])
        self.assertEqual(page.reply_auc.xnum, [500, 2688])                 # 가로 = 쌓인 리플레이 수
        self.assertEqual(page.reply_pairs.series[0]['values'], [3, 387])
        self.assertEqual(page.reply_pairs.y_range[0], 0)                   # counts never below 0

        def texts(w):
            out = []
            for c in w.winfo_children():
                try:
                    out.append(str(c.cget('text')))
                except tk.TclError:
                    pass
                out += texts(c)
            return out
        reply = ' '.join(texts(page.reply))
        self.assertIn('세아라', reply)
        self.assertIn('슈타르크 65%', reply)
        self.assertIn('오케아노스 67%', reply)
        self.assertNotIn('크레이그', reply)                                 # two per column (a third overflowed)
        self.assertIn('손행자 45%', reply)
        self.assertNotIn('우사', reply)                                     # a 58% reply is not a low reply
        self.assertIn('해강 상대 → 일레느 74% (26/35)', reply)
        # 12-03 16:1x 설계 34 §7.13: 데이터 검증 수치 한 줄
        self.assertIn('데이터 검증 — 픽 순서 확인 58판 (어긋남 0) · 속성 다시 읽어 고친 칸 123 · 확인 못 해 학습에서 뺀 판 45', reply)
        collect = ' '.join(texts(page.collect))
        self.assertIn('● 정지', collect)
        self.assertIn('이번 수집 52판 / 목표 1000', collect)


if __name__ == '__main__':
    unittest.main()
