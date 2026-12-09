"""2026-11-09 live run: automatic Inferas at 100+ red energy on account2.

1. The region list paused with dimension_scroll_unavailable: ManagerDevice had no scroll.
2. The stage-5 preparation was cancelled in a loop: its cancel button scored .960-.965.
3. The sale warning for hero+ gems/grindstones was unknown (user: sell automatically).
"""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer
from rta_local.backend import ManagerDevice

ROOT = Path(__file__).resolve().parents[1]


class InferathPreparationTests(unittest.TestCase):
    def test_live_preparation_is_the_dimension_screen_not_a_dungeon_cancel(self):
        rec = Recognizer(ROOT / 'profiles/account2.json')
        rec.dimension.enabled = True
        o = rec.recognize(Image.open(ROOT / 'evidence/dimension-auto-20261109/inferath-prep-account2.png').convert('RGB'))
        self.assertEqual(o.state, 'dimension_preparation')
        self.assertEqual((o.facts['region'], o.facts['stage'], o.facts['repeat'], o.facts['red_cost']),
                         ('inferath', 5, 30, 5))

    def test_gem_and_grindstone_sale_warning_is_the_audited_sale_warning(self):
        # 18:29 account2 waited on this dimension-only wording. User decision: sell.
        image = Image.open(ROOT / 'evidence/dimension-auto-20261109/sale-warning-gems-account2.png').convert('RGB')
        for account in (1, 2, 3):
            o = Recognizer(ROOT / f'profiles/account{account}.json').recognize(image)
            self.assertEqual((o.state, o.facts.get('warning_confirmed')), ('sale_warning', 'true'), account)

    def test_manager_device_scroll_is_a_touch_wheel_step(self):
        calls = []

        class Probe(ManagerDevice):
            def __init__(self):pass
            def tap(self, point, *, wheel=None, drag_end=None):calls.append((point, wheel, drag_end))

        Probe().scroll([812, 340], 1)
        self.assertEqual(calls, [([812, 340], 1, None)])


if __name__ == '__main__':
    unittest.main()
