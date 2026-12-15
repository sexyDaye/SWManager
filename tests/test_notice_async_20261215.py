"""2026-12-15 21:4x (design 41): the equipment-notice OCR (~1.5 s PowerShell) ran on every new frame while a
Trial batch was in flight, so each account's recognition took 1.6 s. It now runs beside the loop, only for
a still screen, and its answer is used only for frames that still look like the one it read."""
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

import numpy as np
from PIL import Image

from swmanager.arena_notice import EquipmentNotice

ROOT = Path(__file__).resolve().parents[1]


def noise(seed):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (562, 1000, 3), dtype=np.uint8))


class AsyncNoticeTests(unittest.TestCase):
    def notice(self, lines, delay=0.0):
        n = EquipmentNotice(); calls = []
        def ocr(image):
            calls.append(image.size); time.sleep(delay); return lines
        n.ocr = ocr
        return n, calls

    def wait(self, n):
        if n.job is not None:n.job.join(5)

    def test_moving_frames_never_start_ocr_and_never_wait(self):
        n, calls = self.notice([{'text': 'x', 'words': []}], delay=1.0)
        started = time.perf_counter()
        for seed in range(6):self.assertEqual(n.facts(noise(seed)), {})
        self.assertLess(time.perf_counter() - started, .5)
        self.assertEqual(calls, [])

    def test_still_dialog_is_read_once_in_the_background_then_reused(self):
        lines = [{'text': 'notice', 'words': []}]
        n, calls = self.notice(lines, delay=.3)
        frame = noise(1)
        started = time.perf_counter()
        self.assertEqual(n.facts(frame), {})
        self.assertEqual(n.facts(frame.copy()), {})          # still: OCR starts, the loop does not wait
        self.assertLess(time.perf_counter() - started, .25)
        self.wait(n)
        seen = []
        with mock.patch('swmanager.arena_notice.classify', side_effect=lambda im, l: seen.append((im.size, l)) or {'state': 'arena_notice'}):
            self.assertEqual(n.facts(frame.copy()), {'state': 'arena_notice'})
            self.assertEqual(n.facts(frame.copy()), {'state': 'arena_notice'})
            self.assertEqual(n.facts(noise(2)), {})          # another screen never borrows the text
        self.assertEqual(seen, [((1000, 562), lines)] * 2)   # the current frame's pixels each time
        self.assertEqual(len(calls), 1)

    def test_still_screen_without_notice_is_not_read_again(self):
        n, calls = self.notice(None)
        frame = noise(3)
        for _ in range(3):n.facts(frame.copy())
        self.wait(n)
        for _ in range(5):self.assertEqual(n.facts(frame.copy()), {})
        self.assertEqual(len(calls), 1)

    def test_real_notice_screens_are_alike_only_to_themselves(self):
        root = ROOT / 'evidence/arena-notice-20261211'
        if not (root / 'unchecked.png').is_file():self.skipTest('local pause screenshots')
        a = EquipmentNotice.thumbnail(Image.open(root / 'unchecked.png').convert('RGB'))
        b = EquipmentNotice.thumbnail(Image.open(root / 'checked.png').convert('RGB'))
        self.assertTrue(EquipmentNotice.alike(a, a.copy()))
        tower = ROOT / 'tests/fixtures/tower-floor-20261215/account1-43.png'
        self.assertFalse(EquipmentNotice.alike(a, EquipmentNotice.thumbnail(Image.open(tower).convert('RGB'))))
        # checked vs unchecked differ only in the small square: one OCR text serves both frames, and the
        # checkbox is read from the current pixels (an old answer must never untick 'today')
        self.assertTrue(EquipmentNotice.alike(a, b))
        from swmanager.daily_missions import ocr_lines
        unchecked = Image.open(root / 'unchecked.png').convert('RGB')
        n = EquipmentNotice();n.ocr = lambda image: ocr_lines(image.resize((1000, 562), Image.Resampling.LANCZOS))
        n.facts(unchecked);n.facts(unchecked.copy());self.wait(n)
        self.assertEqual(n.facts(unchecked.copy()).get('today_checked'), False)
        f = n.facts(Image.open(root / 'checked.png').convert('RGB'))
        self.assertEqual((f.get('state'), f.get('today_checked')), ('arena_notice', True))


if __name__ == '__main__':unittest.main()
