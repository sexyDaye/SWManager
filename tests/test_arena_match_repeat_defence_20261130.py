"""2026-11-30 user: "아까 무승부 난 상대에게 계속 대전 걸어서 날개 날리고 있더라".
account1 drew twice and lost once against the same '대전' user (one defence):
the list row key missed the user after a scroll. The preparation screen's
defence portraits are now the last check before a wing is spent (3 accounts)."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
from PIL import Image
from swmanager.vision import Observation
from swmanager.arena_match import defence_key, same_defence, encode_defence, decode_defence, encode_key
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence/arena-match-20261110'
SPEC = json.loads((ROOT / 'profiles/templates/arena/match/match.json').read_text(encoding='utf8'))


def norm(name):
    return Image.open(FIX / f'{name}.png').convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS)


def raw(name):
    return Image.open(FIX / f'{name}.png').convert('RGB')


class DefenceKeyTests(unittest.TestCase):
    def test_same_screen_matches_and_other_defences_do_not(self):
        keys = {n: defence_key(norm(n), SPEC['slots']) for n in ('i1', 'i2', 'i3', 'i4')}
        for n, k in keys.items():
            self.assertTrue(same_defence(k, [keys[n]]))
            self.assertFalse(same_defence(k, [v for m, v in keys.items() if m != n]), n)
        # i2 and i4 both hold one defender: three equal empty slots, one different portrait
        self.assertFalse(same_defence(keys['i2'], [keys['i4']]))

    def test_small_capture_noise_still_matches(self):
        im = norm('i2'); k = defence_key(im, SPEC['slots'])
        noise = np.random.default_rng(1).integers(-6, 7, (562, 1000, 3))
        noisy = Image.fromarray(np.clip(np.asarray(im, dtype=np.int16) + noise, 0, 255).astype(np.uint8))
        self.assertTrue(same_defence(defence_key(noisy, SPEC['slots']), [k]))

    def test_round_trip(self):
        k = defence_key(norm('i2'), SPEC['slots'])
        self.assertTrue(np.array_equal(decode_defence(json.loads(json.dumps(encode_defence(k)))), k))


class RepeatDefenceTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.w.device.drag = Mock(return_value=True)
        self.w.rec.arena = SimpleNamespace(match=SimpleNamespace(spec=SPEC))
        self.a.set_phase('drain')
        self.a.open_completed_badge = lambda *args: False

    def see(self, state, facts, now, image):
        o = Observation(state, facts, {})
        self.w.rec.observation = o; self.w.streak = 2; self.w.last_image = image
        self.a.recent_exit_taps = {}
        return self.a.tick(o, now)

    def prep(self, image, now, defenders=1):
        facts = {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': defenders}
        self.see('arena_preparation', facts, now, image)
        self.see('arena_preparation', facts, now + 1, image)

    def drew_against(self, account, name, result='draw'):
        """An earlier fight's stored outcome: a draw/defeat against that defence."""
        k = defence_key(norm(name), SPEC['slots'])
        other = np.zeros((30, 225), bool); other[3, 3] = True          # a row key the list will not match
        self.w.store.flag(account, 'arena_match_avoid', [{'key': encode_key(other), 'at': time.time(),
                                                          'result': result, 'defence': encode_defence(k)}])

    def viewed(self):
        """The list tapped a row the row key did not recognise."""
        self.a.match_scan = {**self.a.match_scan, 'pending': np.zeros((30, 225), bool)}

    def test_drawn_defence_is_cancelled_without_a_wing_on_every_account(self):
        for n, account in enumerate(('account1', 'account2', 'account3')):
            with self.subTest(account=account):
                self.w.id = account; self.a.pending_start = False; self.a.prep_defence = None
                self.drew_against(account, 'i2')
                self.viewed()
                self.prep(raw('i2'), 100 + n * 10)
                self.assertEqual(self.w.last_action, 'arena_match_skip')
                self.assertFalse(self.a.pending_start)
                avoid = self.w.store.flag(account, 'arena_match_avoid')
                self.assertEqual(len(avoid), 2)                          # the missed row key is learned
                self.assertTrue(avoid[1]['alias'])
                self.assertEqual(avoid[1]['at'], avoid[0]['at'])        # same 24 h window
                saved = list((Path(self.w.cfg['data_dir']) / 'arena-match-avoid').glob(f'{account}-*-prep.png'))
                self.assertEqual(len(saved), 1)

    def test_a_different_defence_is_still_fought_and_its_defence_kept(self):
        self.drew_against(self.w.id, 'i4', result='defeat')
        self.viewed()
        self.prep(raw('i2'), 100)
        self.assertEqual(self.w.last_action, 'arena_start')
        self.assertTrue(self.a.pending_start)
        fought = self.w.store.flag(self.w.id, 'arena_match_fought')
        self.assertTrue(same_defence(decode_defence(fought['defence']), [defence_key(norm('i2'), SPEC['slots'])]))

    def test_draw_result_stores_the_defence_for_next_time(self):
        self.viewed()
        self.prep(raw('i2'), 100)
        fought = self.w.store.flag(self.w.id, 'arena_match_fought'); fought['draw'] = True
        self.w.store.flag(self.w.id, 'arena_match_fought', fought)
        self.a.settle_match_opponent()
        self.assertEqual(len(self.a.avoided_match_defences()), 1)
        self.a.pending_start = False; self.a.prep_defence = None
        self.viewed()
        self.prep(raw('i2'), 120)
        self.assertEqual(self.w.last_action, 'arena_match_skip')

    def test_moving_portraits_wait_for_a_settled_frame(self):
        self.viewed()
        facts = {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 1}
        taps = len(self.f.adb.taps)
        self.see('arena_preparation', facts, 100, raw('i4'))
        self.see('arena_preparation', facts, 101, raw('i2'))
        self.assertEqual(len(self.f.adb.taps), taps)
        self.see('arena_preparation', facts, 102, raw('i2'))
        self.assertEqual(self.w.last_action, 'arena_start')


if __name__ == '__main__':
    unittest.main()
