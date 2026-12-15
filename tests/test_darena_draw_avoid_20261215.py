"""User 2026-12-15 16:5x: "옥절 드로우 누르고. 차레나도 드로우 뜨면 아레나처럼 드로우하고 해당상대에게는
다시 도전 안하도록". 옥절 sat in a dimension-arena stalemate for over an hour: the only DRAW sample (12-05) was
the button dimmed by the confirmation popup, so the plain bright button was never read. Now both samples count, a
draw puts the picked opponent on the account's never-again list, and the list skips that card. All accounts.
Design: docs/design/17-dimension-arena.md (2026-12-15)."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Observation, Recognizer
from swmanager.dimension_arena import DimensionArenaVision
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/darena-draw-20261215'
LISTS = ROOT / 'qa-native/dimension-arena-20261113'


def norm(path):
    return Image.open(path).convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS)


class DrawScreens(unittest.TestCase):
    def test_bright_draw_button_and_draw_result_on_three_profiles(self):
        for account in ('account1', 'account2', 'account3'):
            r = Recognizer(ROOT / f'profiles/{account}.json')
            r.darena.enabled = True
            o = r.recognize(Image.open(FIX / 'account2-battle-draw-button.png').convert('RGB'))
            self.assertEqual((o.state, o.facts.get('draw_button')), ('darena_battle', True), account)
            o = r.recognize(Image.open(FIX / 'account2-draw-result.png').convert('RGB'))
            self.assertEqual((o.state, o.facts.get('draw')), ('darena_result', True), account)


@unittest.skipUnless(LISTS.exists(), 'captured opponent lists are required')
class AvoidCards(unittest.TestCase):
    def setUp(self):
        self.v = DimensionArenaVision(ROOT / 'profiles')
        self.a, self.b = norm(LISTS / '04-match-list.png'), norm(LISTS / '10-match-list2.png')

    def test_only_the_same_opponent_card_is_avoided(self):
        self.v.avoid = [self.v.card(self.a, 'left')]
        self.assertEqual(self.v.avoided(self.a), ['left'])
        self.assertEqual(self.v.avoided(self.b), [])          # other opponents on another day
        self.v.avoid = [self.v.card(self.a, 'middle'), self.v.card(self.b, 'right')]
        self.assertEqual(self.v.avoided(self.a), ['middle'])
        self.assertEqual(self.v.avoided(self.b), ['right'])

    def test_list_facts_carry_avoided_slots(self):
        self.v.enabled = True
        self.v.avoid = [self.v.card(self.a, 'left')]
        self.assertEqual(self.v.facts(self.a, self.a, None), {'state': 'darena_list', 'avoid': ['left']})
        self.assertEqual(self.v.facts(self.b, self.b, None), {'state': 'darena_list'})


@unittest.skipUnless(LISTS.exists(), 'captured opponent lists are required')
class Flow(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.results = []

    def worker(self, wid):
        w = self.f.w if wid == 'a1' else self.f.worker(wid)[0]
        w.rec.darena = DimensionArenaVision(ROOT / 'profiles'); w.rec.darena.enabled = True
        w.dimension_arena.load_avoid()
        return w

    def step(self, w, state, facts, now):
        o = Observation(state, facts, {}); w.rec.observation = o; w.streak = 2
        return w.dimension_arena.tick(o, now)

    def test_draw_opponent_is_skipped_next_time_on_every_account(self):
        a = norm(LISTS / '04-match-list.png')
        for wid in ('a1', 'a2', 'a3'):
            w = self.worker(wid); c = w.dimension_arena
            w.start_remote('c-' + wid, 'dimension_arena', lambda *x: self.results.append(x))
            self.step(w, 'darena_lobby', {'darena_wings': 3}, 0); self.assertEqual(w.last_action, 'darena_fight')
            w.rec.darena.last_list = a
            self.step(w, 'darena_list', {}, 2); self.assertEqual(w.last_action, 'darena_pick_left')
            self.assertEqual(c.task['picked']['slot'], 'left')
            self.step(w, 'darena_prep', {}, 4); self.assertEqual(w.last_action, 'darena_start')
            self.step(w, 'darena_battle', {'auto': True, 'draw_button': True}, 6)
            self.assertEqual(w.last_action, 'darena_draw')
            self.step(w, 'darena_draw_confirm', {'yes_xy': [411, 370]}, 8)
            self.assertEqual(w.last_action, 'darena_draw_yes')
            self.step(w, 'darena_result', {'victory': False, 'draw': True}, 10)
            self.assertEqual(len(w.store.flag(w.id, 'darena_avoid')), 1, wid)
            self.assertNotIn('picked', c.task)
            # The same list again: the vision itself now marks the left card.
            self.assertEqual(w.rec.darena.facts(a, a, None)['avoid'], ['left'])
            self.step(w, 'darena_lobby', {'darena_wings': 2}, 12)
            self.step(w, 'darena_list', {'avoid': ['left']}, 14)
            self.assertEqual(w.last_action, 'darena_pick_middle', wid)

    def test_a_win_or_loss_never_adds_and_leaves_no_card_files(self):
        w = self.worker('a1'); c = w.dimension_arena
        w.start_remote('c1', 'dimension_arena', lambda *x: self.results.append(x))
        w.rec.darena.last_list = norm(LISTS / '04-match-list.png')
        self.step(w, 'darena_lobby', {'darena_wings': 3}, 0)
        self.step(w, 'darena_list', {}, 2)
        files = [Path(c.task['picked'][k]) for k in ('name', 'avatar')]
        self.assertTrue(all(p.exists() for p in files))
        self.step(w, 'darena_prep', {}, 4)
        self.step(w, 'darena_result', {'victory': False, 'draw': False}, 6)
        self.assertFalse(w.store.flag(w.id, 'darena_avoid'))
        self.assertFalse(any(p.exists() for p in files))

    def test_all_three_draw_opponents_end_the_request_without_a_fight(self):
        w = self.worker('a2'); c = w.dimension_arena
        w.start_remote('c2', 'dimension_arena', lambda *x: self.results.append(x))
        self.step(w, 'darena_lobby', {'darena_wings': 5}, 0)
        self.step(w, 'darena_list', {'avoid': ['left', 'middle', 'right']}, 2)
        self.assertEqual(w.last_action, 'darena_close_list')
        self.step(w, 'darena_lobby', {'darena_wings': 5}, 4); self.assertEqual(w.last_action, 'darena_back')
        self.assertFalse(self.step(w, 'dungeon_home', {'menu': 'basic'}, 6))
        self.assertFalse(c.active)
        self.assertEqual(self.results[-1][1], 'succeeded')
        self.assertIn('무승부 상대', self.results[-1][2])


if __name__ == '__main__':
    unittest.main()
