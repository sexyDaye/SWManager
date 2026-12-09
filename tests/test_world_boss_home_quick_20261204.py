"""2026-12-04 20:07 옥절: the World Boss '월드' entry tap at the village expired for 30+ minutes.

A full recognition of the village frame takes 2.4~4 s (measured on 옥절's frame with all three profiles) and the
Windows input refuses a frame older than 3 s ('windows_frame_expired'). WorldBossCycle.execute recognized the whole
frame before tapping; the entry tap now takes ArenaCycle.tap's targeted home/menu proof (0.03~0.07 s) like
exploration's home navigation. Every other World Boss screen keeps full recognition. Fake device only, no input.
"""
import time
import unittest
from unittest.mock import Mock

import test_safety as safety
from swmanager.vision import Observation
from swmanager.world_boss import day

ACCOUNTS = ('account1', 'account2', 'account3')
HOME = {'menu': 'basic', 'arena_action': 'arena_world', 'arena_xy': [563, 508], 'energy': 179, 'red_energy': 121}
FRAME_MAX_AGE = 3.0


class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


class SlowDevice:
    """Windows input rule: a tap is refused when its captured frame is older than 3 s."""
    def __init__(self, clock): self.clock, self.taps, self.captured = clock, [], None
    def capture(self):
        from PIL import Image
        self.captured = self.clock(); return Image.new('RGB', (1000, 562))
    def tap(self, xy):
        from swmanager.engine import WindowsInputError
        if self.captured is None: raise WindowsInputError('windows_fresh_capture_required')
        age, self.captured = self.clock() - self.captured, None
        if age > FRAME_MAX_AGE: raise WindowsInputError('windows_frame_expired')
        self.taps.append(xy)


class SlowRecognizer(safety.FakeRecognizer):
    """Full recognition 3.5 s; the navigation-only proofs 0.05 s (옥절 village frame, 20:3x)."""
    def __init__(self, clock):
        super().__init__(); self.clock = clock
        self.navigation = Mock(); self.navigation.facts = self.quick(lambda img, promotion_only=False: {})
        self.arena = Mock(); self.arena.facts = self.quick(lambda img, navigation_only=False: {
            'state': 'arena_home_basic', 'arena_action': 'arena_world', 'arena_xy': [563, 508]})
    def quick(self, fn):
        def run(*a, **k):
            self.clock.t += .05; return fn(*a, **k)
        return run
    def recognize(self, image):
        self.clock.t += 3.5; return super().recognize(image)


class HomeEntry(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account):
        w, _, _ = self.f.worker(account)
        clock = Clock(); w.device = SlowDevice(clock); w.rec = SlowRecognizer(clock)
        w.rec.profile['size'] = [1000, 562]
        c = w.world_boss
        c.task = {'enabled': True, 'id': 'boss-' + account, 'day': day(), 'phase': 'entry', 'played': 0,
                  'started': time.time()}
        c.save(); c.attempts = {}; c.last_input = -1e9; w.arena_cycle.last_input = -1e9
        return w, c

    def test_village_entry_tap_is_sent_even_with_slow_full_recognition_all_accounts(self):
        for account in ACCOUNTS:
            w, c = self.worker(account)
            o = Observation('dungeon_home', dict(HOME), {}); w.rec.observation = o; w.streak = 2
            c.tick(o, 100)
            self.assertEqual(w.device.taps, [[563, 508]], account)      # 1000x562 frame: same point
            self.assertEqual(w.rec.calls, 0, account)                   # no full recognition before the tap
            self.assertEqual(w.last_action, 'arena_world', account)

    def test_entry_still_rechecks_home_anchors_on_a_fresh_frame(self):
        w, c = self.worker('account2')
        w.rec.arena.facts = lambda img, navigation_only=False: {'state': 'arena_lobby'}   # screen moved on
        o = Observation('dungeon_home', dict(HOME), {}); w.rec.observation = o; w.streak = 2
        c.tick(o, 100)
        self.assertEqual(w.device.taps, [])
        w.rec.navigation.facts = lambda img, promotion_only=False: {'promotion': True}
        w.rec.arena.facts = lambda img, navigation_only=False: {
            'state': 'arena_home_basic', 'arena_action': 'arena_world', 'arena_xy': [563, 508]}
        c.tick(o, 110)
        self.assertEqual(w.device.taps, [])                              # a promotion popup blocks the tap

    def test_other_world_boss_screens_keep_full_recognition(self):
        for account in ACCOUNTS:
            w, c = self.worker(account)
            w.arena_cycle.tap = Mock(return_value=True)
            o = Observation('wb_map', {'boss_xy': [500, 300]}, {}); w.rec.observation = o; w.streak = 2
            c.tick(o, 100)
            self.assertEqual(w.arena_cycle.tap.call_args.args[1], 'world_boss_enter', account)
            raw, fresh = w.arena_cycle.tap.call_args.kwargs['checked_frame']
            self.assertIsNotNone(raw); self.assertIs(fresh, o); self.assertEqual(w.rec.calls, 1, account)

    def test_repeat_menu_or_unknown_home_keeps_the_old_routes(self):
        w, c = self.worker('account1')
        w.arena_cycle.tap = Mock(return_value=True)
        o = Observation('dungeon_home', {'menu': 'repeat', 'deselect_xy': [218, 420]}, {})
        w.rec.observation = o; w.streak = 2; c.tick(o, 100)
        self.assertEqual(w.arena_cycle.tap.call_args.args[1], 'arena_deselect')
        o = Observation('dungeon_home', {'menu': 'basic'}, {})                         # no arena anchor read
        w.rec.observation = o; w.streak = 2; c.last_input = -1e9; c.tick(o, 200)
        self.assertEqual(w.arena_cycle.tap.call_args.args[1], 'arena_world')
        self.assertIsNotNone(w.arena_cycle.tap.call_args.kwargs['checked_frame'])     # full recognition path


IDLE_HOME = {'menu': 'basic', 'facility_button': [582, 251], 'idle_facility_verified': True, 'energy': 156,
             'red_energy': 124, 'arena_action': 'arena_world', 'arena_xy': [563, 508]}


class FacilityCheck(unittest.TestCase):
    """2026-12-04 21:05 옥절: the exploration 10-minute check's battle-facility tap expired 3 times in a row."""
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account, point=(582, 251)):
        w, _, _ = self.f.worker(account)
        clock = Clock(); w.device = SlowDevice(clock); w.rec = SlowRecognizer(clock)
        w.rec.profile['size'] = [1000, 562]
        w.rec.arena.locate_idle_facility = w.rec.quick(lambda n, near=None: list(point) if point else None)
        w.rec.arena.locate_facility = w.rec.quick(lambda n, near=None, complete_only=False: list(point) if point else None)
        w.rec.arena.locate_complete = w.rec.quick(lambda n, near=None, kind=None: list(point) if point else None)
        w.arena_cycle.last_input = -1e9
        return w

    def probe(self, w, facts=None):
        c = w.exploration_cycle; c.begin(); c.task.update(probe=True, phase='claim'); c.save()
        c.last_input = -1e9
        o = Observation('dungeon_home', dict(facts or IDLE_HOME), {}); w.rec.observation = o; w.streak = 2
        c.tick(o, 100)
        return c

    def test_ten_minute_check_taps_the_facility_with_slow_full_recognition_all_accounts(self):
        for account in ACCOUNTS:
            w = self.worker(account); self.probe(w)
            self.assertEqual(w.device.taps, [[582, 251]], account)
            self.assertEqual(w.rec.calls, 0, account)
            self.assertEqual(w.last_action, 'select_battle_facility', account)

    def test_moved_or_missing_facility_and_popup_never_tap(self):
        for point in ((590, 251), None):                          # idle tolerance 3 px
            w = self.worker('account2', point); self.probe(w)
            self.assertEqual(w.device.taps, [], point)
        w = self.worker('account2')
        w.rec.navigation.facts = lambda img, promotion_only=False: {'promotion': True}
        self.probe(w); self.assertEqual(w.device.taps, [])
        w = self.worker('account2')
        w.rec.arena.facts = lambda img, navigation_only=False: {'state': 'arena_home_repeat'}
        self.probe(w); self.assertEqual(w.device.taps, [])

    def test_running_facility_uses_the_wider_marker_check(self):
        facts = dict(IDLE_HOME); facts.pop('idle_facility_verified')
        w = self.worker('account3', (588, 255)); self.probe(w, facts)        # within 8 px of a running marker
        self.assertEqual(w.device.taps, [[582, 251]])
        w = self.worker('account3', (592, 251)); self.probe(w, facts)
        self.assertEqual(w.device.taps, [])

    def test_activity_home_route_shares_the_same_proof(self):
        for account in ACCOUNTS:
            w = self.worker(account)
            o = Observation('dungeon_home', dict(IDLE_HOME), {}); w.streak = 2
            self.assertTrue(w.arena_cycle.tap(o, 'select_battle_facility', [582, 251], 100), account)
            self.assertEqual(w.rec.calls, 0, account)
            w2 = self.worker(account)
            self.assertFalse(w2.arena_cycle.tap(o, 'select_battle_facility', [600, 260], 100), account)   # other xy


if __name__ == '__main__':
    unittest.main()
