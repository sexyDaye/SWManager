"""2026-12-17 13:02 희옥: the package shop opened during the hourly daily-mission check.

The cycle owned every frame, so the central ad handler never closed the shop and the hour timed out into a pause
(daily_missions_unverified). A verified ad now yields (returns False) to that handler, on all three profiles, and a
timeout on the plain village ends the hour without a pause.
"""
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.daily_missions import DailyMissionCycle, hour_slot
from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests' / 'fixtures' / 'package-shop-20261217'


def fake(task, rec):
    events = [threading.Event() for _ in range(3)]
    w = SimpleNamespace(id='account3', cfg={'mode': 'live'}, paused=events[0], emergency=events[1], stop=events[2],
                        world_cycle=None, operation=None, store=SimpleNamespace(unresolved=lambda wid: False),
                        expected='x', paused_reason=None, rec=rec)
    w.pause = lambda reason: (setattr(w, 'paused_reason', reason), w.paused.set())
    c = SimpleNamespace(w=w, task=task, options={'enabled': True},
                        extras=SimpleNamespace(complete_today=lambda: False, enabled=lambda: True,
                                               day=lambda: {'complete': False},
                                               handle=lambda image, now: (_ for _ in ()).throw(AssertionError('extras'))),
                        vision=SimpleNamespace(screen=lambda image: None, rune=lambda image: {}), saved=[])
    c.save = lambda: c.saved.append(dict(c.task))
    return c


class PromotionYield(unittest.TestCase):
    def test_package_shop_yields_on_every_profile(self):
        image = Image.open(FIX / 'account3-won-price.png').convert('RGB')
        for prof in ('account1', 'account2', 'account3'):
            with self.subTest(profile=prof):
                rec = Recognizer(ROOT / 'profiles' / f'{prof}.json')
                c = fake({'enabled': True, 'slot': hour_slot(timezone='Asia/Seoul'), 'started': time.time() - 30,
                          'phase': 'route'}, rec)
                self.assertFalse(DailyMissionCycle.tick_image(c, image, time.time()))
                self.assertIsNone(c.w.paused_reason)
                self.assertTrue(c.task['enabled'])
                self.assertEqual(c.task['yielded_promotion'], 'package_shop')

    def test_open_rune_sale_never_yields(self):
        rec = Recognizer(ROOT / 'profiles' / 'account3.json')
        image = Image.open(FIX / 'account3-won-price.png').convert('RGB')
        c = fake({'enabled': True, 'slot': hour_slot(timezone='Asia/Seoul'), 'started': time.time() - 30,
                  'phase': 'collecting', 'sale_oid': 7, 'sale_identity': 'r'}, rec)
        c.vision.sale_confirmation = lambda image: None
        self.assertTrue(DailyMissionCycle.tick_image(c, image, time.time()))
        self.assertNotIn('yielded_promotion', c.task)
        self.assertEqual(c.task['sale_oid'], 7)

    def test_timeout_on_ad_ends_hour_without_pause(self):
        rec = Recognizer(ROOT / 'profiles' / 'account3.json')
        image = Image.open(FIX / 'account3-won-price.png').convert('RGB')
        c = fake({'enabled': True, 'slot': hour_slot(timezone='Asia/Seoul'), 'started': time.time() - 700,
                  'phase': 'route'}, rec)
        self.assertFalse(DailyMissionCycle.tick_image(c, image, time.time()))
        self.assertIsNone(c.w.paused_reason)
        self.assertFalse(c.task['enabled'])

    def test_timeout_on_village_ends_hour_without_pause(self):
        rec = Recognizer(ROOT / 'profiles' / 'account1.json')
        image = Image.open(FIX / 'account1-village.png').convert('RGB')
        slot = hour_slot(timezone='Asia/Seoul')
        c = fake({'enabled': True, 'slot': slot, 'started': time.time() - 700, 'phase': 'route'}, rec)
        self.assertEqual(rec.recognize(image).state, 'dungeon_home')
        self.assertFalse(DailyMissionCycle.tick_image(c, image, time.time()))
        self.assertIsNone(c.w.paused_reason)
        self.assertFalse(c.task['enabled'])
        self.assertEqual(c.task['phase'], 'timeout')
        self.assertEqual(c.task['last_slot'], slot)


if __name__ == '__main__':
    unittest.main()
