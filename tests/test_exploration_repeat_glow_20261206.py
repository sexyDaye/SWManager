"""2026-12-06 11:38 희옥: the exploration claim stood on the open repeat menu for minutes without input.

The full recognition read menu=repeat (navigation rules), but ArenaCycle.tap's fresh-frame proof for
'open_exploration' demanded the Arena 'arena_home_repeat*' anchors, whose bottom icons missed while the
'탐색전투' icon glowed COMPLETE -> the tap was refused silently on every tick. The tap now also accepts the
same navigation proof on the fresh frame (village + repeat menu). Fake device only, no input.
"""
import unittest
from pathlib import Path
from unittest.mock import Mock

import test_safety as safety
from test_world_boss_home_quick_20261204 import ACCOUNTS, Clock, SlowDevice, SlowRecognizer
from swmanager.vision import Observation

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / 'qa-native/exploration-repeat-glow-20261206/account3-repeat-menu-glow-1139.png'
# No wings: the fake account has no raid target, so usable wings would hand the village to Arena first.
REPEAT_HOME = {'menu': 'repeat', 'energy': 255, 'red_energy': 106, 'arena_layout': 'arena_home_repeat',
               'arena_action': 'arena_deselect', 'arena_xy': [218, 420], 'deselect_xy': [263, 440]}


class RepeatMenuGlow(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account, nav=None, route=None):
        w, _, _ = self.f.worker(account)
        clock = Clock(); w.device = SlowDevice(clock); w.rec = SlowRecognizer(clock)
        w.rec.profile['size'] = [1000, 562]
        nav = {'state': 'dungeon_home', 'menu': 'repeat'} if nav is None else nav
        w.rec.navigation.facts = w.rec.quick(lambda img, promotion_only=False, normalized=None:
                                             {} if promotion_only else dict(nav))
        w.rec.arena.facts = w.rec.quick(lambda img, navigation_only=False: dict(route or {}))
        w.arena_cycle.last_input = -1e9
        return w

    def claim(self, w):
        c = w.exploration_cycle; c.begin(); c.task.update(probe=True, phase='claim'); c.save()
        c.last_input = -1e9
        o = Observation('dungeon_home', dict(REPEAT_HOME), {}); w.rec.observation = o; w.streak = 2
        c.tick(o, 100)
        return c

    def test_glowing_repeat_menu_opens_exploration_all_accounts(self):
        for account in ACCOUNTS:
            w = self.worker(account); self.claim(w)
            self.assertEqual(w.device.taps, [[562, 514]], account)
            self.assertEqual(w.last_action, 'open_exploration', account)
            self.assertEqual(w.rec.calls, 0, account)               # no slow full recognition before the tap

    def test_arena_anchor_route_still_works(self):
        w = self.worker('account1', nav={}, route={'state': 'arena_home_repeat'}); self.claim(w)
        self.assertEqual(w.device.taps, [[562, 514]])

    def test_no_tap_when_menu_closed_moved_or_popup(self):
        for nav in ({'state': 'dungeon_home', 'menu': 'basic'}, {'state': 'dungeon_map'}, {}):
            w = self.worker('account3', nav=nav); self.claim(w)
            self.assertEqual(w.device.taps, [], nav)
        w = self.worker('account3')
        w.rec.navigation.facts = lambda img, promotion_only=False, normalized=None: {'promotion': True}
        self.claim(w); self.assertEqual(w.device.taps, [])

    def test_real_frame_reads_repeat_menu_with_every_profile(self):
        from PIL import Image
        from swmanager.vision import Recognizer
        image = Image.open(FRAME).convert('RGB')
        for account in ACCOUNTS:
            rec = Recognizer(ROOT / 'profiles' / f'{account}.json')
            self.assertEqual(rec.arena.facts(image, navigation_only=True), {}, account)   # the old proof missed
            self.assertEqual(rec.navigation.facts(image), {'state': 'dungeon_home', 'menu': 'repeat'}, account)
            self.assertFalse(rec.navigation.facts(image, promotion_only=True), account)


if __name__ == '__main__':
    unittest.main()
