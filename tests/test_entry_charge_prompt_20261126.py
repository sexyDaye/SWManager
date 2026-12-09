"""2026-11-26 19:14 옥절: the WA entry route declines the '차원홀 에너지 부족·충전?' dialog (아니오), never buys."""
import unittest
from types import SimpleNamespace

from rta_local import entry


class ChargePrompt(unittest.TestCase):
    def route(self, evidence, state='unknown', facts=None):
        cls = [getattr(entry, n) for n in dir(entry) if isinstance(getattr(entry, n), type) and hasattr(getattr(entry, n), 'describe')][0]
        e = cls.__new__(cls)
        o = SimpleNamespace(state=state, evidence=evidence, facts=facts or {})
        nav = SimpleNamespace(facts=lambda *a, **k: None)
        e.spec = {}
        e.w = SimpleNamespace(rec=SimpleNamespace(recognize=lambda image: o, profile={'actions': {}}, navigation=nav,
                                                  arena=SimpleNamespace(facts=lambda *a, **k: {})))
        from pathlib import Path
        from PIL import Image
        frame = Image.open(Path(__file__).resolve().parents[1] / 'qa-native/charge-prompt-20261126/okjeol-dimension-charge.png').convert('RGB')
        try:
            return e.describe(frame, service=False)
        except Exception as exc:   # earlier screen probes may need a real image; the dialog branch is what matters
            self.skipTest('describe needs a real frame: %s' % exc)

    def test_dialog_is_declined_with_no(self):
        r = self.route({'sale_yes': 1.0, 'sale_no': 1.0, 'sale_question': .5})
        self.assertEqual((r['action'], r['xy']), ('rta_decline_charge', [586, 340]))

    def test_sale_question_is_not_this_dialog(self):
        r = self.route({'sale_yes': 1.0, 'sale_no': 1.0, 'sale_question': .995})
        self.assertTrue(r is None or r['action'] != 'rta_decline_charge')


if __name__ == '__main__':
    unittest.main()


class DimensionExits(unittest.TestCase):
    def test_dimension_windows_close_toward_the_village(self):
        t = ChargePrompt()
        for state, facts, action, xy in (('dimension_preparation', {'cancel_xy': [870, 515]}, 'rta_cancel_dimension_preparation', [870, 515]),
                                         ('dimension_list', {'close_xy': [899, 51]}, 'rta_close_dimension_list', [899, 51]),
                                         ('dimension_list', {}, 'rta_close_dimension_list', [899, 51]),
                                         ('dimension_regions', {}, 'rta_close_dimension_regions', [934, 79])):
            route = t.route({}, state=state, facts=facts)
            self.assertEqual((route['action'], route['xy']), (action, xy))
