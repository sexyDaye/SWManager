"""2026-12-14 09:04 칸다소바 (user "칸다소바 왜또멈췄니"): the exploration sale raised the 6-star legendary rune
warning ('오늘 하루 다시보지 않기'), read only as the generic 'sale_warning' -> 180 s -> exploration_screen_unverified.
The task ticks '다시보지 않기' once for its own sale, then confirms 예 (design 07 11-09, design 06 12-14)."""
import time
import unittest
from pathlib import Path
from PIL import Image
from tests import test_safety
from swmanager.vision import Observation, Recognizer

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / 'tests/data/explore-rune-warning-20261214/warning-1000.png'
WARNING = {'warning_confirmed': 'true', 'dont_show_label': 'true', 'dont_show_state': 'unchecked'}


class ExplorationRuneWarning(unittest.TestCase):
    def setUp(self):
        self.fx = test_safety.SafetyTests(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.w = self.fx.w; self.c = self.w.exploration_cycle; self.now = 10
        self.fx.rec.profile['size'] = [1000, 562]
        self.fx.rec.profile.setdefault('actions', {}).update(
            {'confirm_sale_warning': [411, 372], 'check_sale_warning_dont_show': [399, 292]})
        self.w.account['sale_conditions_confirmed'] = True
        self.c.begin()

    def step(self, state, facts=None):
        self.now += 3; self.w.streak = 2
        o = Observation(state, facts or {}, {})
        self.fx.rec.observation = o
        self.c.tick(o, self.now)
        return self.w.last_action

    def sell(self):
        self.step('exploration_result_closed', {'xy': [335, 303]})
        self.step('exploration_loot', {'xy': [790, 491], 'sold_verified': False})
        self.step('exploration_selection', {'xy': [668, 494], 'targets': 1})
        self.assertEqual(self.step('exploration_sale_confirm', {'xy': [414, 341]}), 'confirm_exploration_sale')
        self.assertTrue(self.c.task.get('operation'))

    def test_real_frame_reads_as_the_generic_warning_on_all_profiles(self):
        im = Image.open(FRAME)
        for a in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / f'profiles/{a}.json').recognize(im)
            self.assertEqual((o.state, o.facts), ('sale_warning', WARNING), a)

    def test_ticks_dont_show_once_then_confirms_yes(self):
        self.sell()
        before = len(self.fx.adb.taps)
        self.assertEqual(self.step('sale_warning', WARNING), 'check_exploration_sale_warning_dont_show')
        self.assertEqual(len(self.fx.adb.taps), before + 1)
        tick = self.fx.adb.taps[-1]
        self.assertEqual(self.step('sale_warning', WARNING), 'check_exploration_sale_warning_dont_show')  # waits
        taps = len(self.fx.adb.taps)
        self.assertEqual(taps, before + 1)
        self.c.task['dont_show_at'] = time.time() - 5           # the tick did not show within 2 s
        self.assertEqual(self.step('sale_warning', WARNING), 'confirm_exploration_sale_warning')
        self.assertNotEqual(self.fx.adb.taps[-1], tick)
        self.assertEqual(len(self.fx.adb.taps), taps + 1)
        self.assertFalse(self.w.paused.is_set())

    def test_checked_box_goes_straight_to_yes(self):
        self.sell()
        self.assertEqual(self.step('sale_warning', {**WARNING, 'dont_show_state': None}),
                         'confirm_exploration_sale_warning')

    def test_late_warning_yes_waits_for_sold_mark(self):
        # 09:22: '예' came 18 min after the sale question (paused on the warning); the SOLD wait counts from '예'.
        self.sell()
        self.c.task['financial_at'] = time.time() - 1100; self.c.task['sale_confirm_at'] = time.time() - 1100
        self.assertEqual(self.step('sale_warning', {**WARNING, 'dont_show_state': None}),
                         'confirm_exploration_sale_warning')
        self.step('exploration_loot', {'xy': [800, 489], 'close_xy': [884, 49], 'sold_verified': False})
        self.assertFalse(self.w.paused.is_set())
        self.step('exploration_loot_sold', {'xy': [800, 489], 'close_xy': [884, 49], 'sold_verified': True})
        self.assertFalse(self.w.paused.is_set())
        self.assertTrue(self.c.task.get('sold_seen'))

    def test_never_confirms_a_warning_without_its_own_sale(self):
        self.step('exploration_result_closed', {'xy': [335, 303]})
        taps = len(self.fx.adb.taps)
        self.step('sale_warning', WARNING)
        self.assertEqual(len(self.fx.adb.taps), taps)
        self.assertNotEqual(self.w.last_action, 'confirm_exploration_sale_warning')


if __name__ == '__main__':
    unittest.main()
