"""2026-11-19 20:50 account2 / 20:54 account3: legendary artifact sale warning.

The selection sale asked "전설 등급 아티팩트가 포함되어 있습니다. 정말 판매하겠습니까?"
with a '오늘 하루 다시보지 않기' checkbox. The wording was unknown, so both
accounts paused (unknown_screen_persisted). User rule: tick the checkbox, then sell.
"""
import time
import unittest
from pathlib import Path
from PIL import Image, ImageDraw

import test_safety as fixture
from swmanager.vision import Observation, Recognizer

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'evidence/artifact-sale-20261119'
ACCOUNTS = ('account1', 'account2', 'account3')
WARNING = {'warning_confirmed': 'true', 'dont_show_label': 'true', 'dont_show_state': 'unchecked'}


def ticked(image):
    image = image.copy(); d = ImageDraw.Draw(image)
    d.line([(750, 556), (764, 576), (792, 532)], fill=(240, 220, 40), width=7)
    return image


class ArtifactWarningRecognition(unittest.TestCase):
    def test_real_artifact_warning_is_the_audited_sale_warning_all_accounts(self):
        for shot in ('artifact-warning-account2.png', 'artifact-warning-account3.png'):
            image = Image.open(EVIDENCE / shot).convert('RGB')
            for account in ACCOUNTS:
                o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
                self.assertEqual(o.state, 'sale_warning', (shot, account))
                self.assertEqual({k: o.facts.get(k) for k in WARNING}, WARNING, (shot, account))

    def test_ticked_checkbox_is_not_reported_unchecked(self):
        image = ticked(Image.open(EVIDENCE / 'artifact-warning-account2.png').convert('RGB'))
        for account in ACCOUNTS:
            o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
            self.assertEqual(o.state, 'sale_warning', account)
            self.assertIsNone(o.facts.get('dont_show_state'), account)

    def test_older_rune_and_gem_warnings_have_no_checkbox_fact(self):
        image = Image.open(ROOT / 'evidence/dimension-auto-20261109/sale-warning-gems-account2.png').convert('RGB')
        for account in ACCOUNTS:
            o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
            self.assertEqual(o.state, 'sale_warning', account)
            self.assertIsNone(o.facts.get('dont_show_state'), account)

    def test_checkbox_action_is_registered_for_all_accounts(self):
        import json
        for account in ACCOUNTS:
            p = json.loads((ROOT / f'profiles/{account}.json').read_text(encoding='utf8'))
            self.assertEqual(p['actions']['check_sale_warning_dont_show'], [766, 560])


class ArtifactWarningFlow(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def flow(self, account):
        w, adb, rec = self.f.worker(account)
        rec.profile['actions']['check_sale_warning_dont_show'] = [7, 8]
        def screen(state, facts, now):
            rec.observation = Observation(state, facts, {'verified': True}); w.tick(now); w.tick(now + .1)
        return w, adb, screen

    def test_tick_then_sell_all_accounts(self):
        for account in ACCOUNTS:
            w, adb, screen = self.flow(account)
            screen('sell_confirm', {'sale_confirmed': True}, 0)
            operation = w.operation
            self.assertIsNotNone(operation)
            screen('sale_warning', dict(WARNING), 1)
            self.assertEqual(w.last_action, 'check_sale_warning_dont_show', account)
            screen('sale_warning', {'warning_confirmed': 'true', 'dont_show_label': 'true'}, 2)   # ticked
            self.assertEqual(w.last_action, 'confirm_sale_warning', account)
            self.assertEqual(w.operation, operation)
            self.assertFalse(w.paused.is_set())
            self.assertEqual([t for t in adb.taps if t == (7, 8) or list(t) == [7, 8]].__len__(), 1, account)

    def test_tick_never_repeated_and_sale_goes_on_if_tick_does_not_show(self):
        for account in ACCOUNTS:
            w, adb, screen = self.flow(account)
            screen('sell_confirm', {'sale_confirmed': True}, 0)
            screen('sale_warning', dict(WARNING), 1)
            self.assertEqual(w.last_action, 'check_sale_warning_dont_show')
            screen('sale_warning', dict(WARNING), 2)             # tick not drawn yet: wait, no toggle
            self.assertEqual(w.last_action, 'check_sale_warning_dont_show')
            w.sale_dont_show_tap = (w.operation, time.monotonic() - 5)
            screen('sale_warning', dict(WARNING), 3)
            self.assertEqual(w.last_action, 'confirm_sale_warning', account)
            self.assertFalse(w.paused.is_set())

    def test_warning_without_checkbox_sells_at_once(self):
        for account in ACCOUNTS:
            w, adb, screen = self.flow(account)
            screen('sell_confirm', {'sale_confirmed': True}, 0)
            screen('sale_warning', {'warning_confirmed': 'true'}, 1)
            self.assertEqual(w.last_action, 'confirm_sale_warning', account)

    def test_checkbox_needs_a_tracked_sale(self):
        w, adb, screen = self.flow('account2')
        with self.assertRaises(ValueError):
            w.plan(Observation('sale_warning', dict(WARNING), {}))


if __name__ == '__main__':
    unittest.main()
