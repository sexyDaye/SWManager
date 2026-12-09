"""Design 41 (2026-12-09 speed): the identity switch waited at least 5 s between inputs (6-9 s per step).
With changed_gap the next input follows 0.8 s after the screen changed; a tapped screen that lingers still
waits the full input_gap (no double tap). Defaults keep the login route unchanged."""
import itertools
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image
from swmanager.startup_login import run
from swmanager.identity_rotation import ACTIONS

A = Image.new('RGB', (1920, 1080), (10, 10, 10))
B = Image.new('RGB', (1920, 1080), (20, 20, 20))
HOME = Image.new('RGB', (1920, 1080), (30, 30, 30))
FACTS = {id(A): {'state': 'identity_village', 'startup_action': 'identity_profile', 'startup_xy': [60, 52]},
         id(B): {'state': 'identity_settings', 'startup_action': 'identity_other_login', 'startup_xy': [500, 300]}}


class Gap(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.taps = []; self.after = 0; self.clock = 0.0
        self.w = SimpleNamespace(id='account3', account={'id': 'account3'}, control=threading.RLock(), history=[],
                                 daily_startup={'run_id': 'gap'},
                                 rec=SimpleNamespace(startup=SimpleNamespace(facts=lambda im: {}),
                                                     navigation=SimpleNamespace(
                                                         facts=lambda im: {'state': 'dungeon_home'} if im is HOME else {})))

    def capture(self):
        # A until tapped, then A lingers for `linger` reads, then B until tapped, then home.
        if not self.taps: return A
        if len(self.taps) == 1:
            self.after += 1
            return A if self.after <= self.linger else B
        return HOME

    def tap(self, xy): self.taps.append((round(self.clock, 2), tuple(xy)))

    def go(self, linger, **kw):
        self.linger = linger
        transport = SimpleNamespace(connect=lambda: None, capture=self.capture, tap=self.tap)

        def tick():
            self.clock += 0.25
            return self.clock
        with patch('swmanager.startup_login.time.monotonic', side_effect=tick):
            run(self.w, {'data_dir': self.temp.name}, lambda: True, Mock(), SimpleNamespace(wait=lambda s: False),
                transport=transport, extra=lambda im: dict(FACTS.get(id(im), {})), extra_actions=ACTIONS,
                run_id='gap', **kw)
        return self.taps

    def test_changed_screen_is_tapped_quickly(self):
        taps = self.go(0, changed_gap=0.8, poll=0.25)
        self.assertEqual([t[1] for t in taps][:2], [(115, 100), (960, 577)])   # 1000x562 points scaled to 1920x1080
        self.assertLess(taps[1][0] - taps[0][0], 3.0)

    def test_lingering_tapped_screen_is_not_tapped_twice_before_input_gap(self):
        taps = self.go(12, changed_gap=0.8, poll=0.25)
        first = [t for t in taps if t[1] == (115, 100)]
        if len(first) > 1:
            self.assertGreaterEqual(first[1][0] - first[0][0], 5.0)

    def test_default_keeps_five_seconds(self):
        taps = self.go(0)
        self.assertGreaterEqual(taps[1][0] - taps[0][0], 5.0)


if __name__ == '__main__':
    unittest.main()
