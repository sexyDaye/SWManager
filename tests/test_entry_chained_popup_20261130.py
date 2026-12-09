"""Design 09 2026-11-30 17:20: account3 closed one ad during World Arena entry and the next ad (초특가 패키지, X at the
same point) appeared; the same route signature read as 'still closing' and the entry paused after 12 s.
A verified popup still there 3 s after its close tap is closed again (max 4); within 3 s it is never re-tapped."""
import time
import unittest
from pathlib import Path

from PIL import Image

from tests import test_rta_entry_start as _base



ROOT = Path(__file__).resolve().parents[1]


class ChainedPopup(unittest.TestCase):
    setUpClass = _base.EntryStartTests.__dict__['setUpClass']   # real saved screens + recognizer
    worker = _base.EntryStartTests.worker

    def popup(self):
        return Image.open(ROOT / 'evidence/wa-entry-20261130/account3_package_popup.png').convert('RGB')

    def test_same_popup_after_3s_is_closed_again(self):
        w, c, entry, _ = self.worker('account2')
        shop = self.popup(); w.device.capture.return_value = shop
        entry.tick(c, shop)
        self.assertEqual(w.device.tap.call_count, 1)
        entry.tick(c, shop)                                   # within 3 s: still waiting, no second tap
        self.assertEqual(w.device.tap.call_count, 1)
        c.task['entry_promotion_pending']['sent_at'] -= 4     # the next ad is still there 4 s later
        entry.tick(c, shop)                                   # clears the gate
        entry.tick(c, shop)                                   # closes again on a fresh, re-verified X
        self.assertEqual(w.device.tap.call_count, 2)
        w.pause.assert_not_called()

    def test_retries_are_capped(self):
        w, c, entry, _ = self.worker('account2')
        shop = self.popup(); w.device.capture.return_value = shop
        entry.tick(c, shop)
        for _ in range(6):
            c.task['entry_promotion_pending']['sent_at'] -= 4
            entry.tick(c, shop); entry.tick(c, shop)
        self.assertEqual(w.device.tap.call_count, 5)          # first close + 4 re-closes
        c.task['entry_promotion_pending']['sent_at'] -= 13
        entry.tick(c, shop)
        w.pause.assert_called_once_with('world_arena_entry_unacknowledged')


if __name__ == '__main__':
    unittest.main()
