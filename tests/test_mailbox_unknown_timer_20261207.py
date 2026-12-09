"""2026-12-07 14:03 옥절 (user: "옥절 또 지혼자 멋대로 크리구매하고 멈췄어.. 제발 재방방지 조치좀 똑바로해").

Not a crystal purchase: the hourly mailbox bought heart energy (hearts 1640 -> 140, crystals 1053 before and after).
The account paused (unknown_screen_persisted) 0.5 s after the heart purchase on the 'purchase complete' popup:
 1. frames handled by the mailbox/daily cycle never reset the unknown-screen timer (started 14:00:55);
 2. the quantity dialog fading out after heart_buy is no longer 'owned' and fell through to that stale timer.
"""
import time
import unittest
from unittest.mock import patch

from swmanager.vision import Observation
import test_safety as fixture
from test_mailbox_20261121 import worker, cycle, img, mailbox_slot
from swmanager.mailbox import MailVision


class EngineTimer(unittest.TestCase):
    def test_mailbox_handled_frames_restart_the_unknown_timer(self):
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.w; w.cfg['unknown_grace'] = 10
        w.rec.observation = Observation('unknown', {}, {}); w.tick(0)
        self.assertEqual(w.unrecognized_since, 0)
        with patch.object(w.mailbox_cycle, 'tick_image', return_value=True):
            w.tick(60)                                   # mailbox owns the frame
        self.assertIsNone(w.unrecognized_since)
        w.tick(61)                                       # first frame back in normal handling
        self.assertFalse(w.paused.is_set())

    def test_daily_cycle_handled_frames_restart_the_unknown_timer(self):
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.w; w.cfg['unknown_grace'] = 10
        w.rec.observation = Observation('unknown', {}, {}); w.tick(0)
        with patch.object(w.mailbox_cycle, 'tick_image', return_value=False), \
                patch.object(w.daily_cycle, 'tick_image', return_value=True):
            w.tick(60)
        self.assertIsNone(w.unrecognized_since)

    def test_unknown_screen_still_pauses_without_a_cycle(self):
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.w; w.cfg['unknown_grace'] = 10
        w.rec.observation = Observation('unknown', {}, {})
        w.tick(0); w.tick(11)
        self.assertEqual(w.reason, 'unknown_screen_persisted')


class FadingQuantityDialog(unittest.TestCase):
    def started(self, phase, opened, last_input_age):
        w = worker(img('heart-qty-1.png'))
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': True, 'slot': mailbox_slot(), 'started': time.time(), 'phase': phase,
                  'done': [], 'purchases': 0, 'opened': opened, 'expect_hearts': 140}
        c.last_input = 100.0 - last_input_age
        return w, c

    def test_own_quantity_dialog_after_the_purchase_is_waited_for(self):
        w, c = self.started('bought', ['shop'], 1)
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(w.device.taps, [])

    def test_foreign_quantity_dialog_is_still_left_alone(self):
        for phase, age in (('shop', 1), ('bought', 20)):
            w, c = self.started(phase, ['shop'], age)
            self.assertFalse(c.tick_image(w.device.image, 100.0), (phase, age))
            self.assertEqual(w.device.taps, [])


if __name__ == '__main__':
    unittest.main()
