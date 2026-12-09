"""Design 29 B: fast banner watcher groups frames into one event and OCRs the best frame once."""
import time
import unittest
from unittest import mock

from PIL import Image

from rta_local import banner_watch


class FakeAdapter:
    account = 'account2'

    def __init__(self):
        self.combat = True
        self.last_stage_seen = 'animation'
        self.submitted = []

    def banner_ocr_busy(self):
        return False

    def submit_banner_ocr(self, image, box, source=''):
        self.submitted.append((image, box, source))


class FakeRenderer:
    def __init__(self):
        self.n = 0

    def try_capture(self):
        self.n += 1
        return Image.new('RGB', (1920, 1080), (self.n % 255, 0, 0))


class FakeDevice:
    def __init__(self):
        self.renderer = FakeRenderer()

    def _read_frame(self):
        raise AssertionError('the watcher must never take the ADB path')


class Watcher(unittest.TestCase):
    def test_one_event_one_ocr_with_best_frame(self):
        a, d = FakeAdapter(), FakeDevice()
        seq = iter([[(400, 200, 200, 30)]] * 6 + [[]] * 40)
        scores = iter([.1, .3, .9, .2, .2, .2])
        with mock.patch('rta_local.skill_banner.find_array', lambda im: next(seq, [])):
            w = banner_watch.BannerWatcher(a, d, fps=200)
            real_mean = None
            w.start()
            time.sleep(.8)
            w.stop.set()
            w.thread.join(1)
        self.assertEqual(len(a.submitted), 1)
        self.assertEqual(a.submitted[0][1], (400, 200, 200, 30))
        self.assertEqual(a.submitted[0][2], 'watch')

    def test_idle_off_combat_or_on_our_turn(self):
        a, d = FakeAdapter(), FakeDevice()
        a.last_stage_seen = 'turn'
        w = banner_watch.BannerWatcher(a, d, fps=200)
        self.assertFalse(w.active())
        a.last_stage_seen = 'animation'
        a.combat = False
        self.assertFalse(w.active())

    def test_paused_during_our_turn_pending(self):
        # 2026-11-27: turn_pending after our skill choice is still our turn (adapter.own_turn).
        a, d = FakeAdapter(), FakeDevice()
        w = banner_watch.BannerWatcher(a, d, fps=200)
        a.last_stage_seen = 'turn_pending'
        a.own_turn = True
        self.assertFalse(w.active())
        a.own_turn = False
        self.assertTrue(w.active())                       # the opponent's timer screen

    def test_no_ocr_job_once_our_turn_began(self):
        a, d = FakeAdapter(), FakeDevice()
        w = banner_watch.BannerWatcher(a, d, fps=200)
        w.event = {'box': (400, 200, 200, 30), 'first': 0, 'last': 0, 'score': .5, 'image': None}
        a.own_turn = True
        w.flush(force=True)
        self.assertEqual(a.submitted, [])
        self.assertEqual(w.metrics['own_turn_skips'], 1)
        w.event = {'box': (400, 200, 200, 30), 'first': 0, 'last': 0, 'score': .5, 'image': None}
        a.own_turn = False
        w.flush(force=True)
        self.assertEqual(len(a.submitted), 1)


class FindArray(unittest.TestCase):
    def test_find_equals_find_array(self):
        import glob
        import numpy as np
        from rta_local.skill_banner import find, find_array
        for f in sorted(glob.glob('data-runtime/banner-debug/*.jpg'))[:5]:
            im = Image.open(f).convert('RGB')
            self.assertEqual(find(im), find_array(np.asarray(im.resize((1000, 562))).astype(np.int16)))


if __name__ == '__main__':
    unittest.main()
