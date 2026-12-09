"""2026-12-05 17:4x 차원 아레나 새 시즌 — 빈 방어·공격 덱 (세 계정 공통, 설계 17 같은 날 절).

사용자: "전부다 차원아레나 화면확인필요인데 확인해서 조치해".
새 시즌에 덱이 비어 다에·희옥은 '대전하기'가 회색, 옥절은 빈 준비 화면 → unknown 정지. 덱을 일부 채우자
빈 칸이 있는데 '전투시작'을 눌러 '모든 슬롯에 몬스터가 배치되지 않았습니다' 창이 떴다.
이제 빈 칸이 있으면 시작하지 않고 취소 → 로비 뒤로 → 마을에서 'failed · 새 시즌 덱 비어 있음'으로 끝낸다.
"""
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
Q = ROOT / 'qa-native' / 'darena-new-season-20261205'
OLD = ROOT / 'qa-native' / 'dimension-arena-20261113'


def frame(name):
    path = Q / (name + '.png') if not str(name).endswith('.png') else Path(name)
    return Image.open(path).convert('RGB')


class Vision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Q.exists():
            raise unittest.SkipTest('captured frames are required')
        from swmanager.vision import Recognizer
        cls.recognizers = [Recognizer(ROOT / f'profiles/account{n}.json') for n in (1, 2, 3)]

    def see(self, r, name):
        r.darena.enabled = True
        try:
            return r.recognize(frame(name))
        finally:
            r.darena.enabled = False

    def test_new_season_screens_for_every_account_profile(self):
        for r in self.recognizers:
            for name in ('dar-16384', 'dar-16448'):          # 다에·희옥: 회색 '대전하기'
                o = self.see(r, name)
                self.assertEqual((o.state, o.facts.get('fight_disabled')), ('darena_lobby', True), name)
                self.assertEqual(o.facts.get('darena_wings'), 15, name)
            o = self.see(r, 'd4')                               # 방어 배치 뒤 켜진 '대전하기'
            self.assertEqual(o.state, 'darena_lobby')
            self.assertFalse(o.facts.get('fight_disabled'))
            for name in ('dar-16416', 'h4'):                    # 공격 덱 4칸 모두 빈 준비 화면
                o = self.see(r, name)
                self.assertEqual(o.state, 'darena_prep', name)
                self.assertEqual(len(o.facts.get('empty_slots') or []), 4, name)
            o = self.see(r, 'o5')                               # 2칸만 채운 준비 화면
            self.assertEqual(o.state, 'darena_prep')
            self.assertIn('bottom', o.facts.get('empty_slots') or [])
            for name in ('o8', 'h5', 'd5'):                     # 4칸 다 찬 준비 화면
                o = self.see(r, name)
                self.assertEqual(o.state, 'darena_prep', name)
                self.assertFalse(o.facts.get('empty_slots'), name)
            o = self.see(r, 'o4')                               # '모든 슬롯에…' 창
            self.assertEqual(o.state, 'darena_deck_incomplete')

    def test_draw_popup_and_draw_result_for_every_profile(self):
        # 2026-12-05 18:30 account1: 8-minute stalemate -> game asks to end as a draw.
        for r in self.recognizers:
            o = self.see(r, 'draw-popup')
            self.assertEqual(o.state, 'darena_draw_confirm')
            o = self.see(r, 'draw-result')
            self.assertEqual((o.state, o.facts.get('draw'), o.facts.get('victory')), ('darena_result', True, False))
            for name in ('o4', 'dar-16384', 'h5'):
                self.assertNotEqual(self.see(r, name).state, 'darena_draw_confirm', name)
        if OLD.exists():
            o = self.see(self.recognizers[0], OLD / '09-after-victory-tap.png')
            self.assertFalse(o.facts.get('draw'))

    def test_draw_button_shape_ignores_brightness(self):
        import numpy as np
        v = self.recognizers[1].darena
        dim = frame('draw-popup').resize((1000, 562), Image.Resampling.LANCZOS)
        self.assertTrue(v.draw_button(dim))
        bright = Image.fromarray(np.clip(np.asarray(dim, np.float32) * 1.45, 0, 255).astype(np.uint8))
        self.assertTrue(v.draw_button(bright))                 # 확인 창 없이 밝은 실제 버튼 가정
        others = [Q / n for n in ('dar-16384.png', 'o8.png', 'draw-result.png', 'h4.png')]
        if OLD.exists():
            others += [OLD / n for n in ('06-battle.png', '07-battle-auto.png', '08-battle-later.png', '01-world.png')]
        for p in others:
            self.assertFalse(v.draw_button(frame(p).resize((1000, 562), Image.Resampling.LANCZOS)), p.name)

    def test_old_season_screens_are_unchanged(self):
        if not OLD.exists():
            self.skipTest('old frames missing')
        r = self.recognizers[0]
        o = self.see(r, OLD / '03-dim-lobby.png')
        self.assertEqual(o.state, 'darena_lobby')
        self.assertFalse(o.facts.get('fight_disabled'))
        o = self.see(r, OLD / '05-after-fight-tap.png')
        self.assertEqual(o.state, 'darena_prep')
        self.assertFalse(o.facts.get('empty_slots'))
        for name in ('04-match-list.png', '10-match-list2.png'):
            self.assertEqual(self.see(r, OLD / name).state, 'darena_list')


class Cycle(unittest.TestCase):
    def make(self):
        from swmanager.dimension_arena import DimensionArenaCycle
        c = DimensionArenaCycle.__new__(DimensionArenaCycle)
        self.taps, self.done = [], []
        c.last_input, c.last_state = -1e9, None
        c.task = {'id': 'x', 'enabled': True, 'phase': 'fight', 'fought': 0, 'wins': 0,
                  'progress_at': 9e18}
        c.callback = None
        c.save = lambda: None
        store = SimpleNamespace(unresolved=lambda account: None, flag=lambda *a: None)
        c.w = SimpleNamespace(id='account2', name='옥절', expected=None, streak=2, operation=None, store=store,
                              paused=threading.Event(), emergency=threading.Event(), stop=threading.Event(),
                              dimension_cycle=SimpleNamespace(active=False, exiting=False, task={}),
                              arena_cycle=SimpleNamespace(tap=lambda o, name, xy, now: self.taps.append(name) or True))
        c.finish = lambda status, detail: self.done.append((status, detail))
        return c

    def step(self, c, state, now, **facts):
        return c.tick(SimpleNamespace(state=state, facts=facts), now)

    def test_empty_attack_deck_never_starts_and_ends_on_village(self):
        c = self.make()
        self.step(c, 'darena_prep', 10, empty_slots=['leader', 'left', 'right', 'bottom'])
        self.assertNotIn('darena_start', self.taps)
        self.assertEqual(c.task['phase'], 'return')
        self.step(c, 'darena_prep', 12, empty_slots=['leader', 'left', 'right', 'bottom'])
        self.step(c, 'darena_lobby', 14, darena_wings=15)
        self.assertEqual(self.taps, ['darena_cancel_preparation', 'darena_back'])
        self.assertFalse(self.step(c, 'dungeon_home', 16))
        self.assertEqual(self.done[0][0], 'failed')
        self.assertIn('공격 덱이 비어', self.done[0][1])

    def test_half_filled_deck_does_not_start(self):
        c = self.make()
        self.step(c, 'darena_prep', 10, empty_slots=['bottom'])
        self.assertNotIn('darena_start', self.taps)

    def test_full_deck_still_starts(self):
        c = self.make()
        self.step(c, 'darena_prep', 10)
        self.assertEqual(self.taps, ['darena_start'])

    def test_incomplete_popup_answers_no_only(self):
        c = self.make()
        self.step(c, 'darena_deck_incomplete', 10, no_xy=[586, 339])
        self.assertEqual(self.taps, ['darena_incomplete_no'])
        self.assertEqual(c.task.get('deck_missing'), '공격')

    def test_grey_fight_button_ends_with_defense_message(self):
        c = self.make()
        c.task['phase'] = 'enter'
        self.step(c, 'darena_lobby', 10, darena_wings=15, fight_disabled=True)
        self.assertNotIn('darena_fight', self.taps)
        self.step(c, 'darena_lobby', 12, darena_wings=15, fight_disabled=True)
        self.assertEqual(self.taps, ['darena_back'])
        self.step(c, 'dungeon_home', 14)
        self.assertIn('방어 덱이 비어', self.done[0][1])

    def test_draw_confirm_says_yes_and_counts_a_draw(self):
        c = self.make()
        c.w.cfg = {'data_dir': self.tmp()}
        c.task['in_battle'] = True
        self.step(c, 'darena_draw_confirm', 10, yes_xy=[411, 370])
        self.assertEqual(self.taps, ['darena_draw_yes'])
        self.step(c, 'darena_result', 12, victory=False, draw=True)
        self.assertEqual((c.task['fought'], c.task['wins'], c.task['draws']), (1, 0, 1))
        self.assertIn('1무', c.summary())

    def test_draw_button_in_battle_is_pressed(self):
        c = self.make()
        self.step(c, 'darena_battle', 10, auto=True, draw_button=True)
        self.assertEqual(self.taps, ['darena_draw'])
        c2 = self.make()
        self.step(c2, 'darena_battle', 10, auto=True, draw_button=False)
        self.assertEqual(self.taps, [])

    def tmp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return d.name

    def test_zero_wings_with_grey_button_is_a_normal_zero(self):
        c = self.make()
        c.task['phase'] = 'enter'
        c.task['zero_wings_verified_at'] = 1
        self.step(c, 'darena_lobby', 10, darena_wings=0, fight_disabled=True)
        self.step(c, 'dungeon_home', 14)
        self.assertEqual(self.done[0][0], 'succeeded')


if __name__ == '__main__':
    unittest.main()
