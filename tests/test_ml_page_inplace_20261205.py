"""관리자 '학습 · 승률' 탭 — 학습 회차 끝 멈춤 줄이기 (설계 12, 정리 문서 §3 11번, 2026-12-05).

회차 끝에 대응표·인식 지표·타일·상단 칩을 통째로 지우고 다시 만들어 0.8 s 안팎 멈췄다(오프라인 측정
qa-native/ml-tab-stall-20261205). 모양이 같으면 같은 위젯의 글자·색·막대만 고치고, 모양이 바뀌면 새로 만든다.
임시 폴더만 사용 — 실제 data-runtime은 읽지도 쓰지 않는다.
"""
import copy
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from swmanager import ml_metrics
from test_ml_page_20261202 import make_runtime


def replies(first_wins=12, best_wins=8, with_rel=True, worst=True):
    rp = {'built': '2026-12-05 09:00:00', 'matches': 3500, 'pairs_20': 41,
          'history': [{'at': '2026-12-05 09:00:00', 'matches': 3500, 'auc_data': .55, 'auc_reply': .56,
                       'pairs_20': 41, 'pairs_50': 9,
                       'check': {'pick_ok': 3400, 'pick_order_bad': 2, 'reread_fixed_slots': 5, 'excluded': 3}}],
          'first_reply': [{'name': '루시엔', 'games': 20, 'first_wins': first_wins,
                           'best': [{'name': '베르데하일', 'wins': best_wins, 'games': 10}],
                           'worst': [{'name': '카미야', 'wins': 3, 'games': 10}] if worst else []}],
          'reliable': [{'vs': '루시엔', 'pick': '베르데하일', 'wins': 20, 'games': 31}] if with_rel else []}
    return rp


class InPlaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.rt = make_runtime(self.base)
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('no display: %s' % exc)
        self.root.geometry('1000x800')
        from swmanager.dashboard import Dashboard
        from swmanager.ml_page import MlPage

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
        self.page = MlPage(ui, frame)
        self.root.update()
        self.data = ml_metrics.load(root=self.base, runtime=self.rt)
        self.data['replies'] = replies()

    def tearDown(self):
        self.root.destroy()
        self.tmp.cleanup()

    def names(self, container):
        return [str(w) for w in container.winfo_children()]

    def render(self, d):
        self.page.render(d)
        self.root.update()

    def test_replies_text_updates_in_place_and_shape_change_rebuilds(self):
        p = self.page
        self.render(self.data)
        before = self.names(p.reply)
        head = p._reply_cells['rows'][0][0]
        d = copy.deepcopy(self.data)
        d['replies'] = replies(first_wins=15, best_wins=9)
        self.render(d)
        self.assertEqual(before, self.names(p.reply))
        self.assertIs(head, p._reply_cells['rows'][0][0])
        self.assertEqual(head.cget('text'), '루시엔  20판 · 75%')
        name, count = p._reply_cells['rows'][0][1][0][0]
        self.assertEqual(name.cget('text'), ' 베르데하일 90%')
        self.assertEqual(count.cget('text'), ' 9/10')
        # 대응이 50% 아래로 내려가면 '높은 대응' 칸에서 빠짐 → 모양이 바뀌어 새로 만듦
        d = copy.deepcopy(d)
        d['replies'] = replies(first_wins=15, best_wins=4)
        self.render(d)
        self.assertNotEqual(before, self.names(p.reply))
        self.assertEqual(p._reply_cells['rows'][0][1][0], [])
        # 같은 결과를 전체 그리기로 만든 것과 글자가 같음
        model = p.reply_model(d['replies'], d['replies']['history'])
        self.assertEqual(p._reply_cells['shape'], model['shape'])
        self.assertEqual(p._reply_cells['foot'].cget('text'), model['foot'])

    def test_replies_empty_then_filled(self):
        p = self.page
        d = copy.deepcopy(self.data)
        d['replies'] = None
        self.render(d)
        self.assertIsNone(getattr(p, '_reply_cells', None))
        self.render(self.data)
        self.assertEqual(p._reply_cells['rows'][0][0].cget('text'), '루시엔  20판 · 60%')

    def test_recognition_updates_in_place(self):
        p = self.page
        self.render(self.data)
        before = self.names(p.recog)
        value, chip, bar = p._recog_cells['rows'][2][1][0]   # 적 오인식 · 옥절 (열 순서 옥절·다에·희옥)
        self.assertEqual(value.cget('text'), '0.8%')
        d = copy.deepcopy(self.data)
        d['recognition'] = copy.deepcopy(d['recognition'])
        d['recognition']['rows'][2][3]['account2'] = 3.5
        d['recognition']['games']['account2'] = 11
        self.render(d)
        self.assertEqual(before, self.names(p.recog))
        self.assertEqual(value.cget('text'), '3.5%')
        self.assertEqual(chip.cget('text'), '● 미달')
        self.assertAlmostEqual(bar.frac, 1.0 / 3.5)
        self.assertEqual(p._recog_cells['heads'][0].cget('text'), '옥절 · 11판')
        # 값이 생기거나 없어지면 모양이 바뀌어 새로 만듦
        d = copy.deepcopy(d)
        d['recognition']['rows'][3][3]['account2'] = 99.0
        self.render(d)
        self.assertNotEqual(before, self.names(p.recog))
        self.assertIsNotNone(p._recog_cells['rows'][3][1][0])
        # 측정 없음 → 안내문
        d = copy.deepcopy(d)
        d['recognition'] = None
        self.render(d)
        self.assertIsNone(p._recog_cells)

    def test_hero_chips_update_in_place(self):
        p = self.page
        self.render(self.data)
        before = self.names(p.hero_chips)
        self.assertTrue(before)
        d = copy.deepcopy(self.data)
        d['bench'] = copy.deepcopy(d['bench'])
        d['bench']['slopes']['skill']['per100'] = 1.25
        self.render(d)
        self.assertEqual(before, self.names(p.hero_chips))
        self.assertIn('+1.25%p', ' '.join(lp.cget('text') for _, lp in p._hero_cells['labels']))

    def test_update_failure_falls_back_to_full_render(self):
        p = self.page
        self.render(self.data)
        before = self.names(p.reply)
        p._reply_cells['rows'][0][0].destroy()     # 위젯이 사라져 제자리 갱신이 실패하는 경우
        d = copy.deepcopy(self.data)
        d['replies'] = replies(first_wins=15)
        self.render(d)
        self.assertNotEqual(before, self.names(p.reply))
        self.assertEqual(p._reply_cells['rows'][0][0].cget('text'), '루시엔  20판 · 75%')


if __name__ == '__main__':
    unittest.main()
